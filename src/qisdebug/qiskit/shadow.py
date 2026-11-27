"""The shadow simulator: exact outcome distributions, computed apart from the user's job.

A recorded circuit is rebuilt from its QPY bytes and simulated with
``qiskit.quantum_info.Statevector``, never by changing what the user ran. Only
the qubits the circuit touches are simulated, and the final measurements are
turned into a measurement map, so the result is keyed exactly as Qiskit's
counts are (registers separated by spaces, classical bit 0 on the right).

Circuits this cannot treat exactly are skipped with the reason: mid-circuit
measurement, reset or control flow (``dynamic``), unbound parameters, and
anything wider than the memory budget allows.
"""

from __future__ import annotations

from typing import Any

import numpy as np

from ..core.adapter import Skip
from ..core.budget import Budget
from . import convert

MAX_BINDINGS = 16
NON_GATES = frozenset({"measure", "barrier", "delay"})
DYNAMIC = frozenset(
    {"reset", "initialize", "if_else", "while_loop", "for_loop", "switch_case", "box"}
)
DYNAMIC_REASON = "dynamic circuit (mid-circuit measurement, reset or control flow)"


def exact_distribution(
    circuit_b64: str, parameter_values: list[list[float]] | None, budget: Budget
) -> dict[str, float] | Skip:
    """Return the exact outcome distribution of a recorded circuit, keyed like Qiskit counts."""
    try:
        circuit = convert.circuit_from_b64(circuit_b64)
    except Exception as error:  # bytes from another Qiskit version may not load
        return Skip(reason=f"could not load the circuit ({type(error).__name__})")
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


def _single(circuit: Any, budget: Budget) -> dict[str, float] | Skip:
    measurement: dict[int, int] = {}
    measured_qubits: set[int] = set()
    active: set[int] = set()
    gates: list[tuple[Any, list[int]]] = []
    for instruction in circuit.data:
        operation = instruction.operation
        name = operation.name
        qubits = [circuit.find_bit(q).index for q in instruction.qubits]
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
    order = sorted(active)
    reason = budget.too_large(budget.statevector_bytes(len(order)))
    if reason is not None:
        return Skip(reason=reason)
    return _distribution(circuit, gates, order, measurement)


def _distribution(
    circuit: Any, gates: list[tuple[Any, list[int]]], order: list[int], measurement: dict[int, int]
) -> dict[str, float] | Skip:
    position = {qubit: i for i, qubit in enumerate(order)}
    state = _simulate(gates, position)
    if isinstance(state, Skip):
        return state
    clbits = sorted(measurement)
    if not clbits:
        return {}
    probabilities = np.asarray(
        state.probabilities(qargs=[position[measurement[c]] for c in clbits])
    )
    distribution: dict[str, float] = {}
    for outcome, probability in enumerate(probabilities):
        if probability >= 1e-15:
            key = _count_key(circuit, {c: (outcome >> i) & 1 for i, c in enumerate(clbits)})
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
