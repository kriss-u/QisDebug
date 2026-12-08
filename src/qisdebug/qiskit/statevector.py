"""A small statevector simulator: apply gates to amplitudes, with Aer for long runs.

The shadow steps states along a circuit with it, and the transpile
equivalence check runs two circuits from the all-zeros state. Short runs
apply each gate's matrix here, which can be stopped between gates; long
ones go to Aer when it is installed, which fuses gates and uses every core.
"""

from __future__ import annotations

import importlib.util
from functools import lru_cache
from typing import Any

import numpy as np
from numpy.typing import NDArray

from ..core.adapter import Amplitudes

Gate = tuple[Any, list[int]]


def aer_installed() -> bool:
    """Return whether Aer can be imported."""
    return importlib.util.find_spec("qiskit_aer") is not None


def zero_state(width: int) -> Amplitudes:
    """Return ``|0…0⟩`` over ``width`` qubits."""
    state = np.zeros(2 ** max(width, 1), dtype=np.complex128)
    state[0] = 1
    return state


def matrix_of(operation: Any) -> NDArray[np.complex128]:
    """Return an instruction's unitary matrix, qubit 0 the lowest bit (Qiskit's order)."""
    from qiskit.quantum_info import Operator

    return np.asarray(Operator(operation).data, dtype=np.complex128)


def apply(
    state: Amplitudes, matrix: NDArray[np.complex128], qubits: list[int], width: int
) -> Amplitudes:
    """Return ``state`` with ``matrix`` applied to ``qubits`` (a new array; the input is kept).

    The state is viewed as a tensor with one axis per qubit, qubit 0 last,
    and the matrix contracted with the axes of its qubits.
    """
    count = len(qubits)
    tensor = state.reshape([2] * width)
    axes = [width - 1 - q for q in reversed(qubits)]
    gate = matrix.reshape([2] * (2 * count))
    out = np.tensordot(gate, tensor, axes=(list(range(count, 2 * count)), axes))
    return np.ascontiguousarray(np.moveaxis(out, list(range(count)), axes)).reshape(-1)


def run(state: Amplitudes, gates: list[Gate], width: int, use_aer: bool) -> Amplitudes:
    """Return ``state`` after ``gates``, each an operation and the qubits it acts on."""
    if use_aer:
        return _run_with_aer(state, gates, width)
    for operation, qubits in gates:
        state = apply(state, matrix_of(operation), qubits, width)
    return state


@lru_cache(maxsize=1)
def _aer() -> tuple[Any, frozenset[str]]:
    """Return a statevector AerSimulator and the instruction names it runs."""
    from qiskit_aer import AerSimulator

    simulator = AerSimulator(method="statevector")
    target = simulator.target
    # Without a target every gate goes as its matrix, which is slower but right.
    return simulator, frozenset(target.operation_names if target is not None else ())


def _user_defined(operation: Any) -> bool:
    """Return whether ``operation`` is a plain gate or instruction built from a definition."""
    from qiskit import circuit

    return type(operation) in (circuit.Gate, circuit.Instruction)


def _run_with_aer(state: Amplitudes, gates: list[Gate], width: int) -> Amplitudes:
    """Run ``gates`` from ``state`` in one Aer job and return the final state.

    Aer runs only the instructions it knows; any other (a library gate such
    as ``QFTGate``, a subcircuit made a gate) goes as its matrix. Aer knows
    instructions by name, so a subcircuit made a gate and named ``"cz"``
    goes as its matrix too, or Aer would run a CZ in its place.
    """
    from qiskit import QuantumCircuit
    from qiskit.circuit.library import UnitaryGate
    from qiskit_aer.library import SaveStatevector, SetStatevector

    simulator, known = _aer()
    circuit = QuantumCircuit(width)
    circuit.append(SetStatevector(state), circuit.qubits)
    for operation, qubits in gates:
        if operation.name not in known or _user_defined(operation):
            operation = UnitaryGate(matrix_of(operation), check_input=False)
        circuit.append(operation, qubits)
    circuit.append(SaveStatevector(width), circuit.qubits)
    result = simulator.run(circuit).result()
    return np.asarray(result.get_statevector(), dtype=np.complex128)
