"""Whether a transpiled circuit does what its source does, and which pass broke it.

Two circuits are compared by what they do to the all-zeros state, the one
input a run has, and then to a few random product states, simulating only
the qubits that matter. A broken pass can leave the all-zeros result alone
and still be wrong (two CX gates cancelled across a rotation, say); the
random inputs catch it before a change of input shows it in the counts.

Only the qubits the source circuit's gates act on get random inputs. A
qubit it never touches starts at ``|0⟩`` in every trial, as do ancillas:
the transpiler may build a multi-controlled gate with such an idle qubit as
a helper, because it is known to start at ``|0⟩``. A transpiled circuit
lives on physical qubits: each input goes onto the qubit its initial layout
chose.

* A circuit that ends in measurements is compared by what the measurements
  can see: the distribution over its classical bits, read from whichever
  qubit each bit measures. The transpiler may legally drop diagonal gates
  before a measurement or remove a final swap by measuring the other qubit,
  which changes the state but no outcome.
* A circuit without measurements is compared state for state, up to a
  global phase, reading each qubit where the final layout says it ended,
  with the ancillas back at ``|0⟩``.

Circuits that measure part way, reset or branch are skipped as dynamic.
Parameters still without values are given fixed ones, the same in both
circuits: what a pass does to a symbol it does for every value, so one
generic value tells the circuits apart.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import numpy as np
from numpy.typing import NDArray
from pydantic import BaseModel

from ..core.adapter import Amplitudes, Skip
from ..core.budget import Budget
from . import statevector

TRIALS = 3
SEED = 20261128
TOLERANCE = 1e-6
# Within the domain of every function a parameter expression can hold (arcsin, log).
PARAMETER_RANGE = (0.1, 0.9)
IGNORED = frozenset({"barrier", "delay"})
DYNAMIC = frozenset(
    {"reset", "initialize", "if_else", "while_loop", "for_loop", "switch_case", "box"}
)
# Gates times amplitudes per trial above which the check is too slow to run
# without Aer (about a minute of numpy on one core).
NUMPY_WORK = 2e9


def fresh_reset(name: str, qubits: list[int], touched: set[int]) -> bool:
    """Return whether this is a ``reset`` of qubits no earlier instruction touched.

    A qubit starts in ``|0⟩``, so resetting it before anything acts on it does
    nothing; circuits that reset every qubit first (a common habit) can
    then still be simulated exactly instead of being skipped as dynamic.
    """
    return name == "reset" and not touched.intersection(qubits)


class Verdict(BaseModel):
    """Whether two circuits agree, and if not, how they differ."""

    equivalent: bool
    difference: str = ""


class _Unitary(BaseModel):
    """A circuit's gates (operation, qubit indices) and final measurements (clbit -> qubit)."""

    model_config = {"arbitrary_types_allowed": True}

    gates: list[tuple[Any, list[int]]]
    measured: dict[int, int]
    width: int


def _split(circuit: Any) -> _Unitary | Skip:
    """Return a circuit's gates and its final measurements, or why it cannot be compared."""
    if circuit.num_parameters:
        return Skip(reason="unbound parameters")
    gates: list[tuple[Any, list[int]]] = []
    measured: dict[int, int] = {}
    done: set[int] = set()
    touched: set[int] = set()
    for instruction in circuit.data:
        name = instruction.operation.name
        qubits = [circuit.find_bit(q).index for q in instruction.qubits]
        if name in IGNORED or fresh_reset(name, qubits, touched):
            continue
        touched.update(qubits)
        if name in DYNAMIC or done.intersection(qubits):
            return Skip(reason="dynamic circuit (mid-circuit measurement, reset or control flow)")
        if name == "measure":
            measured[circuit.find_bit(instruction.clbits[0]).index] = qubits[0]
            done.add(qubits[0])
            continue
        gates.append((instruction.operation, qubits))
    return _Unitary(gates=gates, measured=measured, width=circuit.num_qubits)


def _layouts(source: Any, transpiled: Any) -> tuple[list[int], list[int]] | Skip:
    """Return where each source qubit starts and ends on the transpiled circuit's qubits."""
    count = source.num_qubits
    layout = getattr(transpiled, "layout", None)
    if layout is None:
        if transpiled.num_qubits != count:
            return Skip(reason="the circuits have different widths and no layout")
        return list(range(count)), list(range(count))
    initial = [int(i) for i in layout.initial_index_layout(filter_ancillas=True)]
    final = [int(i) for i in layout.final_index_layout(filter_ancillas=True)]
    if len(initial) != count or len(final) != count:
        return Skip(reason="the layout does not cover the source circuit's qubits")
    return initial, final


def compare(
    source: Any, transpiled: Any, budget: Budget, use_layout: bool = True
) -> Verdict | Skip:
    """Return whether ``transpiled`` does what ``source`` does.

    With ``use_layout`` false the two are compared qubit for qubit (two
    snapshots of one transpile between relabelling passes).
    """
    if source.num_parameters or transpiled.num_parameters:
        verdict = compare(*_with_values(source, transpiled), budget, use_layout)
        if isinstance(verdict, Verdict) and verdict.difference:
            verdict.difference += ", with a fixed value given to each parameter"
        return verdict
    left, right = _split(source), _split(transpiled)
    if isinstance(left, Skip):
        return left
    if isinstance(right, Skip):
        return right
    if use_layout:
        placed = _layouts(source, transpiled)
    elif source.num_qubits == transpiled.num_qubits:
        placed = (list(range(source.num_qubits)), list(range(source.num_qubits)))
    else:
        placed = Skip(reason="the snapshots have different widths")
    if isinstance(placed, Skip):
        return placed
    if set(left.measured) != set(right.measured):
        return Verdict(
            equivalent=False,
            difference=(
                f"it measures into classical bits {sorted(right.measured)}, "
                f"the built circuit into {sorted(left.measured)}"
            ),
        )
    return _simulate(left, right, placed, budget)


def fixed_values(names: Iterable[str]) -> dict[str, float]:
    """Return one fixed value for each parameter name, the same on every analysis."""
    ordered = sorted(set(names))
    drawn = np.random.default_rng(SEED).uniform(*PARAMETER_RANGE, size=len(ordered))
    return dict(zip(ordered, drawn.tolist()))


def _with_values(source: Any, transpiled: Any) -> tuple[Any, Any]:
    """Return both circuits with each free parameter given one fixed value, matched by name."""
    values = fixed_values(p.name for circuit in (source, transpiled) for p in circuit.parameters)

    def bound(circuit: Any) -> Any:
        return circuit.assign_parameters({p: values[p.name] for p in circuit.parameters})

    return bound(source), bound(transpiled)


class _Setup(BaseModel):
    """Both circuits on just the qubits that matter, and where each source qubit goes."""

    model_config = {"arbitrary_types_allowed": True}

    source: _Unitary
    target: _Unitary
    starts: list[int]
    ends: list[int]
    reads: list[tuple[int, int]]
    use_aer: bool


def _setup(
    left: _Unitary, right: _Unitary, placed: tuple[list[int], list[int]], budget: Budget
) -> _Setup | Skip:
    """Keep only the qubits either circuit touches (or the layout moves) and renumber them.

    ``starts`` and ``ends`` give, for each kept source qubit, the kept
    target qubit it starts and ends on; ``reads`` pairs, per classical bit,
    the qubit each circuit measures into it.
    """
    initial, final = placed
    touched = {q for _, qubits in right.gates for q in qubits} | set(right.measured.values())
    kept_source = sorted(
        {q for _, qubits in left.gates for q in qubits}
        | set(left.measured.values())
        | {v for v in range(left.width) if initial[v] in touched or final[v] in touched}
        | {v for v in range(left.width) if initial[v] != final[v]}
    )
    kept = sorted(touched | {initial[v] for v in kept_source} | {final[v] for v in kept_source})
    for width in (len(kept_source), len(kept)):
        reason = budget.too_large(budget.statevector_bytes(width))
        if reason is not None:
            return Skip(reason=reason)
    use_aer = statevector.aer_installed()
    if not use_aer and (len(left.gates) + len(right.gates)) * 2 ** len(kept) > NUMPY_WORK:
        return Skip(
            reason=f"{len(kept)} qubits and {len(right.gates)} gates: install Aer to check"
        )
    source_at = {q: i for i, q in enumerate(kept_source)}
    target_at = {q: i for i, q in enumerate(kept)}
    return _Setup(
        source=_renumbered(left, source_at),
        target=_renumbered(right, target_at),
        starts=[target_at[initial[v]] for v in kept_source],
        ends=[target_at[final[v]] for v in kept_source],
        reads=[
            (source_at[left.measured[c]], target_at[right.measured[c]])
            for c in sorted(left.measured)
        ],
        use_aer=use_aer,
    )


def _renumbered(circuit: _Unitary, position: dict[int, int]) -> _Unitary:
    """Return ``circuit`` on its kept qubits, numbered by ``position``."""
    return _Unitary(
        gates=[(op, [position[q] for q in qubits]) for op, qubits in circuit.gates],
        measured={c: position[q] for c, q in circuit.measured.items()},
        width=len(position),
    )


def _simulate(
    left: _Unitary, right: _Unitary, placed: tuple[list[int], list[int]], budget: Budget
) -> Verdict | Skip:
    """Run the all-zeros state, then random product states, through both circuits.

    Qubits the source circuit's gates never touch stay at ``|0⟩``.
    """
    setup = _setup(left, right, placed, budget)
    if isinstance(setup, Skip):
        return setup
    difference = _trial(setup, [_ZERO for _ in setup.starts])
    if difference:
        return Verdict(equivalent=False, difference=difference)
    used = {q for _, qubits in setup.source.gates for q in qubits}
    rng = np.random.default_rng(SEED)
    for _ in range(TRIALS):
        inputs = [_random_qubit(rng) if q in used else _ZERO for q in range(len(setup.starts))]
        difference = _trial(setup, inputs)
        if difference:
            return Verdict(equivalent=False, difference=f"on a random input {difference}")
    return Verdict(equivalent=True)


def _trial(setup: _Setup, inputs: list[Amplitudes]) -> str:
    """Run one input through both circuits; return how they differ (empty if not)."""
    source, target = setup.source, setup.target
    expected = statevector.run(_product(inputs), source.gates, source.width, setup.use_aer)
    placed = dict(zip(setup.starts, inputs))
    prepared = _product([placed.get(i, _ZERO) for i in range(target.width)])
    actual = statevector.run(prepared, target.gates, target.width, setup.use_aer)
    if setup.reads:
        wanted = _clbit_distribution(expected, [s for s, _ in setup.reads], source.width)
        got = _clbit_distribution(actual, [t for _, t in setup.reads], target.width)
        distance = float(np.abs(wanted - got).sum()) / 2
        if distance > TOLERANCE:
            return (
                "its measured outcomes differ from the built circuit's "
                f"(total variation distance {distance:.3f})"
            )
        return ""
    overlap = abs(complex(np.vdot(_embed(expected, setup.ends, target.width), actual)))
    if overlap < 1 - TOLERANCE:
        return f"its output state overlaps the built circuit's by {overlap:.3f}"
    return ""


def _clbit_distribution(
    state: Amplitudes, qubits: list[int], width: int
) -> NDArray[np.float64]:
    """Return the outcome probabilities of measuring ``qubits`` (in that order) of ``state``.

    Entry ``k`` is the probability that the measured bits, read with the
    first of ``qubits`` as the lowest bit, spell ``k``.
    """
    probabilities = (np.abs(state) ** 2).reshape([2] * width)
    kept = [width - 1 - q for q in reversed(qubits)]
    others = tuple(axis for axis in range(width) if axis not in kept)
    marginal = probabilities.sum(axis=others) if others else probabilities
    remaining = sorted(kept)
    return np.asarray(marginal.transpose([remaining.index(a) for a in kept]).reshape(-1))


_ZERO = np.array([1, 0], dtype=np.complex128)


def _random_qubit(rng: np.random.Generator) -> Amplitudes:
    """Return a random single-qubit state."""
    vector = rng.normal(size=2) + 1j * rng.normal(size=2)
    return np.asarray(vector / np.linalg.norm(vector), dtype=np.complex128)


def _product(qubits: list[Amplitudes]) -> Amplitudes:
    """Return the product state with ``qubits[0]`` as qubit 0 (the lowest bit)."""
    state = np.array([1], dtype=np.complex128)
    for qubit in qubits:
        state = np.asarray(np.kron(qubit, state), dtype=np.complex128)
    return state


def _embed(state: Amplitudes, ends: list[int], width: int) -> Amplitudes:
    """Return ``state`` with its qubit ``k`` moved to position ``ends[k]``, others at ``|0⟩``."""
    count = len(ends)
    full = np.kron(_product([_ZERO] * (width - count)), state) if width > count else state
    rest = [p for p in range(width) if p not in ends]
    destination = ends + rest
    tensor = full.reshape([2] * width)
    # Axis a holds qubit width-1-a; qubit k moves to destination[k].
    source_of = {destination[k]: k for k in range(width)}
    order = [width - 1 - source_of[width - 1 - axis] for axis in range(width)]
    return np.ascontiguousarray(tensor.transpose(order), dtype=np.complex128).reshape(-1)
