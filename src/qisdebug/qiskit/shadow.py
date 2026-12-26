"""The shadow simulator: exact states and distributions, computed apart from the user's job.

A recorded circuit is rebuilt from its QPY bytes and simulated with
``qiskit.quantum_info.Statevector``, never by changing what the user ran.

* :func:`exact_distribution` simulates only the qubits a circuit touches and
  turns its final measurements into a measurement map, so the result is
  keyed exactly as Qiskit's counts are (registers separated by spaces,
  classical bit 0 on the right).
* :func:`prefix_state` and :func:`prefix_distribution` evaluate the circuit
  after its first ``upto`` instructions, over all of its qubits, for
  assertions and expectations. Basis labels put qubit 0 on the right.
* :func:`equivalent` compares two circuits' unitaries up to global phase.
* :func:`rebuild` turns recorded ops back into a circuit when no bytes of
  that program were stored.
* :func:`draw` renders a prefix with Qiskit's matplotlib drawer, for the GUI.
* :func:`ancilla_leak` finds an ``AncillaRegister`` qubit still entangled
  with a qubit that a gate then makes interfere.

Circuits this cannot treat exactly are skipped with the reason: mid-circuit
measurement, reset or control flow (``dynamic``), unbound parameters, and
anything larger than the memory budget allows.

Every public function runs on one long-lived thread of its own, one call at
a time. The window and the terminal view call in from short-lived worker
threads, and Qiskit 2.6's allocator crashed the interpreter in ``qpy.load``
on a new thread once earlier threads that had used it were gone. The cached
circuits are also shared objects, which this keeps to a single thread.
"""

from __future__ import annotations

import contextlib
import functools
import importlib.util
import io
import sys
import threading
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path
from typing import Any, NamedTuple, ParamSpec, TypeVar

import numpy as np
from numpy.typing import NDArray

from ..core.adapter import (
    Amplitudes, ConditionalBranch, Evolved, Instruction, PartialMeasurement, Skip,
)
from ..core.budget import Budget
from ..core.model import Op
from . import control_flow, convert, equivalence, gate_names, statevector

MAX_BINDINGS = 16
CACHED_CIRCUITS = 32
NON_GATES = frozenset({"measure", "barrier", "delay"})
IGNORED = frozenset({"barrier", "delay"})
# A walk only reaches a reset that _refusal let through: one on a qubit
# nothing had touched, which does nothing.
WALK_SKIPS = IGNORED | {"reset"}
DYNAMIC = frozenset(
    {"reset", "initialize", "if_else", "while_loop", "for_loop", "switch_case", "box"}
)
DYNAMIC_REASON = "dynamic circuit (mid-circuit measurement, reset or control flow)"
# Aer's statevector_simulator reports the state's probabilities as counts
# for a circuit with no classical bits; those are not measured outcomes.
UNMEASURED_REASON = "the circuit has no classical bits, so its counts are not measured outcomes"


_THREAD_NAME = "qisdebug-shadow"
_SHADOW = ThreadPoolExecutor(max_workers=1, thread_name_prefix=_THREAD_NAME)
# Set once the shadow thread could not start (Pyodide and other builds with
# no threads); from then on shadow work runs on the caller's thread, one call
# at a time.
_NO_THREADS = threading.Event()
_INLINE = threading.RLock()
# Sharp enough to paste into a paper or a slide without blurring.
PASTE_DPI = 200
Params = ParamSpec("Params")
Result = TypeVar("Result")


def _serialised(function: Callable[Params, Result]) -> Callable[Params, Result]:
    """Return ``function`` run on the shadow thread, waiting for its result.

    Where no thread can start, it runs on the caller's thread instead, still
    one call at a time. Only a failure to start the thread falls back; an
    error inside ``function`` is raised as usual.
    """

    @functools.wraps(function)
    def on_shadow_thread(*args: Params.args, **kwargs: Params.kwargs) -> Result:
        if threading.current_thread().name.startswith(_THREAD_NAME):
            return function(*args, **kwargs)
        if not _NO_THREADS.is_set():
            try:
                future = _SHADOW.submit(function, *args, **kwargs)
            except RuntimeError:
                _NO_THREADS.set()
            else:
                return future.result()
        with _INLINE:
            return function(*args, **kwargs)

    return on_shadow_thread


@lru_cache(maxsize=CACHED_CIRCUITS)
def _load_cached(circuit_b64: str) -> Any:
    return convert.circuit_from_b64(circuit_b64)


def _load(circuit_b64: str) -> Any:
    """Return the circuit in ``circuit_b64``, or a Skip if these bytes do not load here."""
    try:
        return _load_cached(circuit_b64)
    except Exception as error:  # bytes from another Qiskit version may not load
        return Skip(reason=f"could not load the circuit ({type(error).__name__})")


@_serialised
def circuit_length(circuit_b64: str) -> int | Skip:
    """Return the number of instructions in a recorded circuit."""
    circuit = _load(circuit_b64)
    return circuit if isinstance(circuit, Skip) else len(circuit.data)


@_serialised
def gate_usage(
    circuit_b64: str, ignored: frozenset[str]
) -> tuple[set[frozenset[int]], set[str]] | Skip:
    """Return the qubit pairs two-qubit gates act on and the gate names a circuit uses."""
    circuit = _load(circuit_b64)
    if isinstance(circuit, Skip):
        return circuit
    pairs: set[frozenset[int]] = set()
    names: set[str] = set()
    for instruction in circuit.data:
        name = instruction.operation.name
        if name in ignored:
            continue
        names.add(name)
        if len(instruction.qubits) == 2:
            pairs.add(frozenset(circuit.find_bit(q).index for q in instruction.qubits))
    return pairs, names


@_serialised
def bound_as(circuit_b64: str, values: dict[str, float], ran_b64: str) -> str | Skip:
    """Return a circuit with each parameter that is no longer free in ``ran_b64`` bound.

    Parameters are matched by name. One that ``values`` does not name was
    dropped by the transpiler and gets a fixed value, as in P5.
    """
    return _bound_as(circuit_b64, tuple(sorted(values.items())), ran_b64)


@lru_cache(maxsize=CACHED_CIRCUITS)
def _bound_as(
    circuit_b64: str, values: tuple[tuple[str, float], ...], ran_b64: str
) -> str | Skip:
    circuit, ran = _load(circuit_b64), _load(ran_b64)
    if isinstance(circuit, Skip):
        return circuit
    if isinstance(ran, Skip):
        return ran
    free = {p.name for p in ran.parameters}
    settled = [p for p in circuit.parameters if p.name not in free]
    if not settled:
        return circuit_b64
    fixed = equivalence.fixed_values(p.name for p in settled) | dict(values)
    bound = convert.qpy_b64(circuit.assign_parameters({p: fixed[p.name] for p in settled}))
    return bound if bound is not None else Skip(reason="the bound circuit could not be stored")


@_serialised
def exact_distribution(
    circuit_b64: str, parameter_values: list[list[float]] | None, budget: Budget
) -> dict[str, float] | Skip:
    """Return the exact outcome distribution of a recorded circuit, keyed like Qiskit counts."""
    circuit = _load(circuit_b64)
    if isinstance(circuit, Skip):
        return circuit
    return _distribution_of(circuit, parameter_values, budget)


def _distribution_of(
    circuit: Any, parameter_values: list[list[float]] | None, budget: Budget
) -> dict[str, float] | Skip:
    if circuit.num_parameters:
        if not parameter_values:
            return Skip(reason="unbound parameters")
        if len(parameter_values) > MAX_BINDINGS:
            return Skip(reason=f"more than {MAX_BINDINGS} parameter bindings")
        parameters = list(circuit.parameters)
        bound = [
            circuit.assign_parameters(dict(zip(parameters, values))) for values in parameter_values
        ]
    else:
        bound = [circuit]
    total: dict[str, float] = {}
    for instance in bound:
        distribution = _single(instance, budget)
        if isinstance(distribution, Skip):
            return distribution
        for key, probability in distribution.items():
            total[key] = total.get(key, 0.0) + probability / len(bound)
    return total


class _Readout(NamedTuple):
    gates: list[tuple[Any, list[int]]]
    active: list[int]
    clbits: dict[int, int]
    measured: set[int]


def _readout(circuit: Any) -> _Readout | Skip:
    measurement: dict[int, int] = {}
    measured_qubits: set[int] = set()
    active: set[int] = set()
    gates: list[tuple[Any, list[int]]] = []
    for instruction in circuit.data:
        operation = instruction.operation
        name = operation.name
        qubits = [circuit.find_bit(q).index for q in instruction.qubits]
        if equivalence.fresh_reset(name, qubits, active):
            continue
        if name in DYNAMIC:
            return Skip(reason=DYNAMIC_REASON)
        if name == "measure":
            clbit = circuit.find_bit(instruction.clbits[0]).index
            measurement[clbit] = qubits[0]
            measured_qubits.add(qubits[0])
            active.add(qubits[0])
            continue
        if name in NON_GATES:
            continue
        if measured_qubits.intersection(qubits):
            return Skip(reason=DYNAMIC_REASON)
        active.update(qubits)
        gates.append((operation, qubits))
    return _Readout(gates, sorted(active), measurement, measured_qubits)


def _single(circuit: Any, budget: Budget) -> dict[str, float] | Skip:
    readout = _readout(circuit)
    if isinstance(readout, Skip):
        return readout
    reason = budget.too_large(budget.statevector_bytes(len(readout.active)))
    if reason is not None:
        return Skip(reason=reason)
    return _distribution(circuit, readout.gates, readout.active, readout.clbits)


def _distribution(
    circuit: Any, gates: list[tuple[Any, list[int]]], order: list[int], measurement: dict[int, int]
) -> dict[str, float] | Skip:
    position = {qubit: i for i, qubit in enumerate(order)}
    state = _simulate(gates, position)
    if isinstance(state, Skip):
        return state
    clbits = sorted(measurement)
    if not clbits:
        if not circuit.num_clbits:
            return Skip(reason=UNMEASURED_REASON)
        return {_count_key(circuit, {}): 1.0}
    # A qubit measured into several clbits gives each the same value, and
    # Statevector.probabilities rejects a qubit listed twice.
    qubits = sorted({measurement[c] for c in clbits})
    probabilities = np.asarray(state.probabilities(qargs=[position[q] for q in qubits]))
    distribution: dict[str, float] = {}
    for outcome, probability in enumerate(probabilities):
        if probability >= 1e-15:
            value = {q: (outcome >> i) & 1 for i, q in enumerate(qubits)}
            key = _count_key(circuit, {c: value[measurement[c]] for c in clbits})
            distribution[key] = distribution.get(key, 0.0) + float(probability)
    return distribution


def _simulate(gates: list[tuple[Any, list[int]]], position: dict[int, int]) -> Any:
    """Return the Statevector of ``gates`` on the qubits in ``position``, or a Skip."""
    from qiskit import QuantumCircuit
    from qiskit.quantum_info import Statevector

    reduced = QuantumCircuit(max(len(position), 1))
    for operation, qubits in gates:
        reduced.append(operation, [position[q] for q in qubits])
    try:
        return Statevector(reduced)
    except Exception as error:  # a non-unitary or unsupported instruction
        return Skip(reason=f"cannot simulate exactly ({type(error).__name__})")


def _count_key(circuit: Any, values: dict[int, int]) -> str:
    """Format clbit values as Qiskit does: last register first, bit 0 of each register rightmost."""
    groups = []
    for register in reversed(list(circuit.cregs)):
        indices = [circuit.find_bit(bit).index for bit in register]
        groups.append("".join(str(values.get(i, 0)) for i in reversed(indices)))
    if not groups:
        return "".join(str(values.get(i, 0)) for i in reversed(range(circuit.num_clbits)))
    return " ".join(groups)


def _prefix(circuit_b64: str, upto: int | None) -> Any:
    """Return the circuit's first ``upto`` instructions as a new circuit, or a Skip."""
    circuit = _load(circuit_b64)
    if isinstance(circuit, Skip) or upto is None or upto == len(circuit.data):
        return circuit
    if upto > len(circuit.data):
        return Skip(reason=f"the recorded circuit has only {len(circuit.data)} instructions")
    prefix = circuit.copy_empty_like()
    for instruction in circuit.data[:upto]:
        prefix.append(instruction)
    return prefix


@_serialised
def prefix_state(circuit_b64: str, upto: int | None, budget: Budget) -> Amplitudes | Skip:
    """Return the statevector after ``upto`` instructions, over all of the circuit's qubits."""
    circuit = _prefix(circuit_b64, upto)
    return circuit if isinstance(circuit, Skip) else _state_of(circuit, budget)


def _state_of(circuit: Any, budget: Budget) -> Amplitudes | Skip:
    from qiskit import QuantumCircuit
    from qiskit.quantum_info import Statevector

    if circuit.num_parameters:
        return Skip(reason="unbound parameters")
    reason = budget.too_large(budget.statevector_bytes(circuit.num_qubits))
    if reason is not None:
        return Skip(reason=reason)
    gates = QuantumCircuit(max(circuit.num_qubits, 1))
    touched: set[int] = set()
    for instruction in circuit.data:
        name = instruction.operation.name
        qubits = [circuit.find_bit(q).index for q in instruction.qubits]
        if name in IGNORED or equivalence.fresh_reset(name, qubits, touched):
            continue
        touched.update(qubits)
        if name == "measure" or name in DYNAMIC:
            return Skip(reason="the circuit measures or resets before this point")
        gates.append(instruction.operation, qubits)
    try:
        return np.asarray(Statevector(gates).data, dtype=np.complex128)
    except Exception as error:  # a non-unitary or unsupported instruction
        return Skip(reason=f"cannot simulate exactly ({type(error).__name__})")


MEASURED_REASON = "the circuit measures or resets before this point"
# Walks longer than this go to Aer when it is installed: it fuses gates and
# uses every core (a 24-qubit, 2,000-gate walk: 6 s instead of 6 minutes),
# but cannot be stopped part way, so single steps stay here.
AER_WALK = 24


@lru_cache(maxsize=CACHED_CIRCUITS)
def _first_measurement(circuit_b64: str) -> int | None:
    """Return the index of the circuit's first measurement, reset or control flow, if any."""
    circuit = _load(circuit_b64)
    if isinstance(circuit, Skip):
        return None
    touched: set[int] = set()
    for index, instruction in enumerate(circuit.data):
        name = instruction.operation.name
        qubits = [circuit.find_bit(q).index for q in instruction.qubits]
        if equivalence.fresh_reset(name, qubits, touched):
            continue
        if name == "measure" or name in DYNAMIC:
            return index
        touched.update(qubits)
    return None


@_serialised
def evolve(
    circuit_b64: str,
    start: tuple[int, Amplitudes] | None,
    upto: int,
    budget: Budget,
    still_wanted: Callable[[], bool],
) -> Evolved | Skip:
    """Return the state after ``upto`` instructions, stepped from ``start``.

    Forward, each instruction's matrix is applied; back, its inverse (every
    instruction before the first measurement is unitary). What cannot be
    computed (unbound parameters, too large, a measurement before
    ``upto``) is refused before any simulation.
    """
    circuit = _load(circuit_b64)
    if isinstance(circuit, Skip):
        return circuit
    refused = _refusal(circuit, circuit_b64, upto, budget)
    if refused is not None:
        return refused
    if start is None:
        start = (0, statevector.zero_state(circuit.num_qubits))
    try:
        if abs(upto - start[0]) > AER_WALK and statevector.aer_installed():
            if not still_wanted():
                return Evolved(*start)
            return _walk_with_aer(circuit, start, upto)
        return _step(circuit, start, upto, still_wanted)
    except Exception as error:  # a non-unitary or unsupported instruction
        return Skip(reason=f"cannot simulate exactly ({type(error).__name__})")


def _refusal(circuit: Any, circuit_b64: str, upto: int, budget: Budget) -> Skip | None:
    """Return why the state after ``upto`` instructions cannot be computed, if it cannot."""
    if upto > len(circuit.data):
        return Skip(reason=f"the recorded circuit has only {len(circuit.data)} instructions")
    if circuit.num_parameters:
        return Skip(reason="unbound parameters")
    reason = budget.too_large(budget.statevector_bytes(circuit.num_qubits))
    if reason is not None:
        return Skip(reason=reason)
    measured = _first_measurement(circuit_b64)
    if measured is not None and measured < upto:
        return Skip(reason=MEASURED_REASON)
    return None


def _step(
    circuit: Any, start: tuple[int, Amplitudes], upto: int, still_wanted: Callable[[], bool]
) -> Evolved:
    """Apply the instructions from ``start`` to ``upto`` (their inverses going back)."""
    width = max(circuit.num_qubits, 1)
    position, state = start
    while position != upto and still_wanted():
        back = upto < position
        instruction = circuit.data[position - 1 if back else position]
        if instruction.operation.name not in WALK_SKIPS:
            matrix = statevector.matrix_of(instruction.operation)
            qubits = [circuit.find_bit(q).index for q in instruction.qubits]
            state = statevector.apply(state, matrix.conj().T if back else matrix, qubits, width)
        position += -1 if back else 1
    return Evolved(position, state)


def _walk_with_aer(circuit: Any, start: tuple[int, Amplitudes], upto: int) -> Evolved:
    """Go from ``start`` to ``upto`` in one Aer run (inverses, in reverse, going back)."""
    position, state = start
    back = upto < position
    span = circuit.data[upto:position][::-1] if back else circuit.data[position:upto]
    gates = [
        (
            instruction.operation.inverse() if back else instruction.operation,
            [circuit.find_bit(q).index for q in instruction.qubits],
        )
        for instruction in span
        if instruction.operation.name not in WALK_SKIPS
    ]
    width = max(circuit.num_qubits, 1)
    return Evolved(upto, statevector.run(state, gates, width, use_aer=True))


class Estimate(NamedTuple):
    """An observable's exact value, and an upper bound on its standard deviation per shot."""

    value: float
    spread: float


# Each label's one-qubit matrix: the Paulis, and the projectors an Estimator accepts.
ONE_QUBIT = {
    "X": np.array([[0, 1], [1, 0]], dtype=np.complex128),
    "Y": np.array([[0, -1j], [1j, 0]], dtype=np.complex128),
    "Z": np.array([[1, 0], [0, -1]], dtype=np.complex128),
    "0": np.array([[1, 0], [0, 0]], dtype=np.complex128),
    "1": np.array([[0, 0], [0, 1]], dtype=np.complex128),
    "+": np.array([[0.5, 0.5], [0.5, 0.5]], dtype=np.complex128),
    "-": np.array([[0.5, -0.5], [-0.5, 0.5]], dtype=np.complex128),
    "r": np.array([[0.5, -0.5j], [0.5j, 0.5]], dtype=np.complex128),
    "l": np.array([[0.5, 0.5j], [-0.5j, 0.5]], dtype=np.complex128),
}
# Amplitudes times one-qubit factors above which estimating takes minutes.
ESTIMATE_WORK = 4e9


@_serialised
def expectation_values(
    circuit_b64: str,
    values: list[float] | None,
    observables: list[dict[str, float]],
    budget: Budget,
) -> list[Estimate] | Skip:
    """Return each observable's exact value on the circuit's final state.

    ``values`` are the circuit's parameters', in the order Qiskit lists them.
    A circuit that measures is skipped: what an Estimator does with it
    depends on the Estimator (P8 looks at those).
    """
    circuit = _load(circuit_b64)
    if isinstance(circuit, Skip):
        return circuit
    if circuit.num_parameters and values is not None:
        circuit = circuit.assign_parameters(dict(zip(circuit.parameters, values)))
    readout = _estimable(circuit, observables, budget)
    if isinstance(readout, Skip):
        return readout
    position = {qubit: i for i, qubit in enumerate(readout.active)}
    state = _simulate(readout.gates, position)
    if isinstance(state, Skip):
        return state
    amplitudes = np.asarray(state.data, dtype=np.complex128)
    found = {
        label: _term_value(amplitudes, position, label)
        for label in {label for terms in observables for label in terms}
    }
    return [_estimate(terms, found) for terms in observables]


def _estimable(
    circuit: Any, observables: list[dict[str, float]], budget: Budget
) -> _Readout | Skip:
    """Return what to simulate to estimate ``observables`` on ``circuit``, or why it cannot be."""
    if circuit.num_parameters:
        return Skip(reason="unbound parameters")
    readout = _readout(circuit)
    if isinstance(readout, Skip):
        return readout
    if readout.measured:
        return Skip(reason="the Estimator's circuit has measurements")
    width = len(readout.active)
    reason = budget.too_large(budget.statevector_bytes(width))
    factors = sum(len(label) - label.count("I") for terms in observables for label in terms)
    if reason is None and factors * 2**width > ESTIMATE_WORK:
        reason = f"{width} qubits and too many observable terms"
    return readout if reason is None else Skip(reason=reason)


def _estimate(terms: Mapping[str, float], found: Mapping[str, float]) -> Estimate:
    """Combine Pauli terms; standard deviations add at most linearly, whatever is grouped."""
    value = sum(weight * found[label] for label, weight in terms.items())
    spread = sum(
        abs(weight) * (max(0.0, 1 - found[label] ** 2) ** 0.5 if set(label) <= set("IXYZ") else 1)
        for label, weight in terms.items()
    )
    return Estimate(float(value), float(spread))


def _term_value(state: Amplitudes, position: Mapping[int, int], label: str) -> float:
    """Return ``⟨state|label|state⟩``; a qubit not in ``position`` is still at ``|0⟩``."""
    width = max(len(position), 1)
    factor, applied = 1.0, state
    for qubit, name in enumerate(reversed(label)):
        if name == "I":
            continue
        matrix = ONE_QUBIT[name]
        if qubit in position:
            applied = statevector.apply(applied, matrix, [position[qubit]], width)
        else:
            factor *= float(np.real(matrix[0, 0]))
    return factor * float(np.real(np.vdot(state, applied)))


class AncillaLeak(NamedTuple):
    """An ancilla still entangled with a qubit when a gate that mixes amplitudes acts on it.

    ``position`` is that gate, ``entangled_by`` the last gate on the
    ancilla before it, and ``label`` the ancilla as its register names it.
    """

    ancilla: int
    label: str
    partner: int
    position: int
    entangled_by: int


ENTANGLED = 1e-6
NONZERO = 1e-9


def _reduced(state: Amplitudes, keep: list[int], width: int) -> NDArray[np.complex128]:
    """Return the density matrix of the qubits in ``keep`` (qubit 0 is the last axis)."""
    tensor = state.reshape([2] * width)
    axes = [width - 1 - qubit for qubit in keep]
    moved = np.moveaxis(tensor, axes, list(range(len(keep)))).reshape(2 ** len(keep), -1)
    return moved @ moved.conj().T


def _entropy(rho: NDArray[np.complex128]) -> float:
    """Return the von Neumann entropy of a density matrix, in bits."""
    values = np.linalg.eigvalsh(rho)
    values = values[values > NONZERO]
    return float(-(values * np.log2(values)).sum())


def _shared(state: Amplitudes, ancilla: int, qubits: list[int], width: int) -> int | None:
    """Return the first of ``qubits`` the ancilla is entangled with, if any."""
    alone = _entropy(_reduced(state, [ancilla], width))
    if alone < ENTANGLED:
        return None
    for qubit in qubits:
        mutual = (
            alone
            + _entropy(_reduced(state, [qubit], width))
            - _entropy(_reduced(state, [ancilla, qubit], width))
        )
        if mutual > ENTANGLED:
            return qubit
    return None


def _mixes(matrix: NDArray[np.complex128]) -> bool:
    """Return whether a gate can make amplitudes interfere: it is not a permutation with phases."""
    return bool((np.count_nonzero(np.abs(matrix) > NONZERO, axis=0) > 1).any())


def _ancilla_labels(circuit: Any, declared: Mapping[int, str]) -> dict[int, str]:
    """Return the circuit's unmeasured ancilla qubits, each with its register name (``anc[0]``).

    ``declared`` holds the ancillas the recording saw in the live circuit.
    The loaded circuit's own ``ancillas`` add those of a run file written
    before registers carried that mark, when its QPY kept the register type.
    """
    measured = {
        circuit.find_bit(q).index
        for instruction in circuit.data
        if instruction.operation.name == "measure"
        for q in instruction.qubits
    }
    labels = {}
    for qubit in circuit.ancillas:
        location = circuit.find_bit(qubit)
        named = [f"{register.name}[{index}]" for register, index in location.registers]
        labels[location.index] = named[0] if named else f"qubit {location.index}"
    labels.update(declared)
    return {index: label for index, label in labels.items() if index not in measured}


@_serialised
def ancilla_leak(
    circuit_b64: str, declared: Mapping[int, str], budget: Budget
) -> list[AncillaLeak] | None | Skip:
    """Return the first ancilla still entangled with a qubit when a mixing gate acts on that qubit.

    ``declared`` maps the qubits the recording saw in an ancilla register
    to their labels. Only ancillas the circuit never measures count (a
    measured one is read on purpose), and only gates before the first
    measurement or reset are walked. A gate that also acts on an ancilla is
    part of computing or uncomputing it and is not a mixing step. The list
    is empty when nothing leaks, and None stands for a circuit with no
    ancilla to examine.
    """
    circuit = _load(circuit_b64)
    if isinstance(circuit, Skip):
        return circuit
    ancillas = _ancilla_labels(circuit, declared)
    if not ancillas:
        return None
    reason = (
        "unbound parameters"
        if circuit.num_parameters
        else budget.too_large(budget.statevector_bytes(circuit.num_qubits))
    )
    if reason is not None:
        return Skip(reason=reason)
    try:
        return _first_leak(circuit, ancillas)
    except Exception as error:  # a non-unitary or unsupported instruction
        return Skip(reason=f"cannot simulate exactly ({type(error).__name__})")


def _first_leak(circuit: Any, ancillas: dict[int, str]) -> list[AncillaLeak]:
    """Walk ``circuit`` to its first measurement and return its first ancilla leak, if any."""
    width = circuit.num_qubits
    state = statevector.zero_state(width)
    touched: set[int] = set()
    last: dict[int, int] = {}
    for position, instruction in enumerate(circuit.data):
        name = instruction.operation.name
        qubits = [circuit.find_bit(q).index for q in instruction.qubits]
        if name in IGNORED or equivalence.fresh_reset(name, qubits, touched):
            continue
        if name == "measure" or name in DYNAMIC:
            break
        touched.update(qubits)
        matrix = statevector.matrix_of(instruction.operation)
        if _mixes(matrix) and not set(qubits) & ancillas.keys():
            for ancilla, at in last.items():
                partner = _shared(state, ancilla, qubits, width)
                if partner is not None:
                    return [AncillaLeak(ancilla, ancillas[ancilla], partner, position, at)]
        state = statevector.apply(state, matrix, qubits, width)
        last.update({q: position for q in qubits if q in ancillas})
    return []


@_serialised
def transpile_equivalence(
    source_b64: str, transpiled_b64: str, budget: Budget, use_layout: bool = True
) -> equivalence.Verdict | Skip:
    """Return whether a transpiled circuit does what its source does (see :mod:`.equivalence`).

    With ``use_layout`` false, two snapshots of one transpile are compared
    qubit for qubit.
    """
    source, transpiled = _load(source_b64), _load(transpiled_b64)
    if isinstance(source, Skip):
        return source
    if isinstance(transpiled, Skip):
        return transpiled
    try:
        return equivalence.compare(source, transpiled, budget, use_layout)
    except Exception as error:  # a non-unitary or unsupported instruction
        return Skip(reason=f"cannot simulate exactly ({type(error).__name__})")


@_serialised
def prefix_distribution(
    circuit_b64: str, upto: int | None, budget: Budget
) -> dict[str, float] | Skip:
    """Return the outcome distribution after ``upto`` instructions.

    If the prefix measures, the result is keyed like Qiskit counts;
    otherwise it is the probability of each basis state of all qubits.
    """
    circuit = _prefix(circuit_b64, upto)
    if isinstance(circuit, Skip):
        return circuit
    if any(instruction.operation.name == "measure" for instruction in circuit.data):
        return _distribution_of(circuit, None, budget)
    state = _state_of(circuit, budget)
    if isinstance(state, Skip):
        return state
    width = max(circuit.num_qubits, 1)
    return {
        format(i, f"0{width}b"): float(abs(amplitude) ** 2)
        for i, amplitude in enumerate(state)
        if abs(amplitude) ** 2 >= 1e-15
    }


@_serialised
def partial_measurement(
    circuit_b64: str, upto: int, budget: Budget, top_k: int
) -> PartialMeasurement | Skip | None:
    """Condition unmeasured wires on ideal outcomes when later gates commute with measurement."""
    circuit = _prefix(circuit_b64, upto)
    return circuit if isinstance(circuit, Skip) else _conditional_state(circuit, budget, top_k)


def _conditional_state(
    circuit: Any, budget: Budget, top_k: int
) -> PartialMeasurement | Skip | None:
    measured = sorted({
        circuit.find_bit(instruction.qubits[0]).index
        for instruction in circuit.data
        if instruction.operation.name == "measure"
    })
    if not measured or len(measured) == circuit.num_qubits:
        return None
    readout = _readout(circuit)
    if isinstance(readout, Skip):
        return readout
    if set(readout.clbits.values()) != readout.measured:
        return Skip(reason="a measurement outcome was overwritten")
    reason = budget.too_large(4 * budget.statevector_bytes(circuit.num_qubits))
    if reason is not None:
        return Skip(reason=reason)
    state = _simulate(readout.gates, {qubit: qubit for qubit in range(circuit.num_qubits)})
    if isinstance(state, Skip):
        return state
    return _branches(circuit, state, measured, readout.clbits, top_k)


def _branches(
    circuit: Any, state: Any, measured: list[int], clbits: dict[int, int], top_k: int
) -> PartialMeasurement:
    probabilities = np.asarray(state.probabilities(qargs=measured))
    axes = np.asarray(state.data, dtype=np.complex128).reshape((2,) * circuit.num_qubits)
    possible = np.flatnonzero(probabilities > 1e-15)
    branches = []
    for outcome in possible[np.argsort(-probabilities[possible], kind="stable")[:top_k]]:
        probability = float(probabilities[outcome])
        bits = {qubit: (int(outcome) >> i) & 1 for i, qubit in enumerate(measured)}
        labels = _count_key(circuit, {bit: bits[qubit] for bit, qubit in clbits.items()})
        selection = tuple(
            bits[qubit] if qubit in bits else slice(None)
            for qubit in reversed(range(circuit.num_qubits))
        )
        # Measuring fixes these axes. The remaining axes stay in Qiskit's little-endian order.
        branch = np.asarray(axes[selection], dtype=np.complex128).ravel() / np.sqrt(probability)
        branches.append(ConditionalBranch(labels, probability, branch))
    return PartialMeasurement(
        [qubit for qubit in range(circuit.num_qubits) if qubit not in measured],
        branches,
        int(len(possible) - len(branches)),
    )


@_serialised
def equivalent(a_b64: str, b_b64: str, budget: Budget, upto: int | None = None) -> bool | Skip:
    """Return whether two unitaries agree up to global phase, ignoring final measurements.

    ``upto`` limits the first circuit to its first ``upto`` instructions.
    """
    from qiskit.quantum_info import Operator

    loaded = [_prefix(a_b64, upto), _load(b_b64)]
    for circuit in loaded:
        if isinstance(circuit, Skip):
            return circuit
    a, b = (circuit.remove_final_measurements(inplace=False) for circuit in loaded)
    if a.num_qubits != b.num_qubits:
        return False
    if a.num_parameters or b.num_parameters:
        return Skip(reason="unbound parameters")
    reason = budget.too_large(budget.operator_bytes(a.num_qubits))
    if reason is not None:
        return Skip(reason=reason)
    try:
        return bool(Operator(a).equiv(Operator(b)))
    except Exception as error:  # a non-unitary instruction has no operator
        return Skip(reason=f"cannot compare as unitaries ({type(error).__name__})")


@_serialised
def rebuild(ops: list[Op], num_qubits: int, num_clbits: int) -> str | Skip:
    """Rebuild a circuit from recorded standard-gate ops and return it as base64 QPY."""
    from qiskit import QuantumCircuit
    from qiskit.circuit.library import get_standard_gate_name_mapping

    standard = get_standard_gate_name_mapping()
    circuit = QuantumCircuit(num_qubits, num_clbits)
    for op in ops:
        if op.name == "barrier":
            circuit.barrier(op.qubits)
            continue
        template = standard.get(op.name)
        if template is None or any(isinstance(p, str) for p in op.params):
            return Skip(reason=f"cannot rebuild '{op.name}' from the record (no circuit bytes)")
        try:
            operation = type(template)(*op.params) if op.params else template
            circuit.append(operation, op.qubits, op.clbits)
        except Exception as error:  # a gate whose constructor differs from its parameters
            return Skip(reason=f"cannot rebuild '{op.name}' ({type(error).__name__})")
    data = convert.qpy_b64(circuit)
    return data if data is not None else Skip(reason="could not serialize the rebuilt circuit")


@_serialised
def load_circuit_file(path: Path) -> str:
    """Read a QPY or OpenQASM 2/3 file and return its first circuit as base64 QPY."""
    from qiskit import qasm2, qasm3, qpy

    if path.suffix == ".qpy":
        with path.open("rb") as handle:
            circuit = qpy.load(handle)[0]
    else:
        text = path.read_text(encoding="utf-8")
        circuit = qasm2.loads(text) if "OPENQASM 2" in text else qasm3.loads(text)
    data = convert.qpy_b64(circuit)
    if data is None:
        raise ValueError(f"could not serialize the circuit in {path}")
    return data


@_serialised
def instructions(circuit_b64: str) -> list[Instruction] | Skip:
    """Return a recorded circuit's instructions: name, qubit and clbit indices, parameters."""
    circuit = _load(circuit_b64)
    if isinstance(circuit, Skip):
        return circuit
    found = []
    for item in circuit.data:
        params: list[float | str] = []
        for value in item.operation.params:
            try:
                params.append(float(value))
            except (TypeError, ValueError):
                params.append(str(value))
        found.append(
            Instruction(
                name=item.operation.name,
                qubits=[circuit.find_bit(q).index for q in item.qubits],
                clbits=[circuit.find_bit(c).index for c in item.clbits],
                params=params,
            )
        )
    return found


class OpenControl(NamedTuple):
    """A controlled gate's control qubits, first control first, and the state they must hold.

    Bit ``i`` of ``state`` is what control ``i`` must read, as Qiskit's
    ``ctrl_state`` integer has it.
    """

    controls: list[int]
    state: int


@_serialised
def open_controls(circuit_b64: str) -> dict[int, OpenControl] | Skip:
    """Return the controlled gates whose ``ctrl_state`` is not all ones, by position."""
    from qiskit.circuit import ControlledGate

    circuit = _load(circuit_b64)
    if isinstance(circuit, Skip):
        return circuit
    found = {}
    for position, item in enumerate(circuit.data):
        operation = item.operation
        if not isinstance(operation, ControlledGate):
            continue
        count = operation.num_ctrl_qubits
        if operation.ctrl_state == (1 << count) - 1:
            continue
        controls = [circuit.find_bit(q).index for q in item.qubits[:count]]
        found[position] = OpenControl(controls, operation.ctrl_state)
    return found


@_serialised
def early_conditions(circuit_b64: str) -> control_flow.Conditions | Skip:
    """Return a circuit's conditions that read bits not written yet (see :mod:`.control_flow`)."""
    circuit = _load(circuit_b64)
    return circuit if isinstance(circuit, Skip) else control_flow.walk(circuit)


@_serialised
def shadowed_gates(
    circuit_b64: str, backend_names: frozenset[str] = frozenset()
) -> dict[int, gate_names.ShadowedGate] | Skip:
    """Return, by position, the user's own gates named like a known operation but acting otherwise.

    See :func:`.gate_names.shadowed`.
    """
    circuit = _load(circuit_b64)
    if isinstance(circuit, Skip):
        return circuit
    return gate_names.shadowed(circuit, backend_names)


@_serialised
def draw_text(circuit_b64: str, upto: int | None) -> str | Skip:
    """Return Qiskit's text drawing of the first ``upto`` instructions, unfolded (one block)."""
    circuit = _prefix(circuit_b64, upto)
    if isinstance(circuit, Skip):
        return circuit
    # Qiskit's text drawer reads sys.stdout.encoding when it is built, and a
    # terminal UI's captured stdout has none; lend it a UTF-8 one meanwhile.
    stand_in = io.TextIOWrapper(io.BytesIO(), encoding="utf8")
    if getattr(sys.stdout, "encoding", None):
        return str(circuit.draw("text", fold=-1))
    with contextlib.redirect_stdout(stand_in):
        return str(circuit.draw("text", fold=-1))


@_serialised
def draw(
    circuit_b64: str, upto: int | None, dark: bool, start: int = 0, paste: bool = False
) -> bytes | Skip:
    """Return Qiskit's matplotlib drawing of instructions ``start`` to ``upto`` as PNG bytes.

    A long circuit squeezed into one figure is unreadable, so callers draw a
    window ending at the cursor; ``start`` is where it begins. A picture to
    paste elsewhere (``paste``) is light, on white, wrapped into rows as
    Qiskit wraps it by default, and sharper; the one shown in the window is
    one row on a transparent background in the window's theme.

    The figure is built without pyplot, so drawing from a GUI worker thread
    never touches the process's interactive backend.
    """
    for module, purpose in (("matplotlib", "matplotlib"), ("pylatexenc", "pylatexenc")):
        if importlib.util.find_spec(module) is None:
            return Skip(reason=f"the Qiskit drawing needs {purpose}: pip install \"qisdebug[gui]\"")
    circuit = _prefix(circuit_b64, upto)
    if isinstance(circuit, Skip):
        return circuit
    if start > 0:
        window = circuit.copy_empty_like()
        for item in circuit.data[start:]:
            window.append(item.operation, item.qubits, item.clbits)
        circuit = window
    from matplotlib.figure import Figure

    figure = Figure()
    style = "iqp-dark" if dark and not paste else "iqp"
    circuit.draw("mpl", ax=figure.add_subplot(), style=style, fold=None if paste else -1)
    buffer = io.BytesIO()
    if paste:
        figure.savefig(buffer, format="png", dpi=PASTE_DPI, bbox_inches="tight", facecolor="white")
    else:
        figure.savefig(buffer, format="png", dpi=110, bbox_inches="tight", transparent=True)
    return buffer.getvalue()
