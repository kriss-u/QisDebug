"""Record only part of a script with ``qisdebug.start()`` and ``qisdebug.end()``.

Run with::

    python examples/multi_circuit.py
    qisdebug runs        # the run this wrote
    qisdebug show        # its verdict

Only the circuits built between ``start()`` and ``end()`` are recorded. Each
gets its own program id; ``qisdebug show --gui`` lets you switch between
them. The two calls are flat (no ``with`` block), so removing them never
means re-indenting your code.
"""

import numpy as np
from qiskit import QuantumCircuit, transpile
from qiskit.providers.basic_provider import BasicSimulator

import qisdebug
from _circuits import ghz_circuit


def bell() -> QuantumCircuit:
    """Return a measured Bell pair."""
    qc = QuantumCircuit(2, 2, name="bell")
    qc.h(0)
    qc.cx(0, 1)
    qc.measure(range(2), range(2))
    return qc


def qft(num_qubits: int = 3) -> QuantumCircuit:
    """Return a measured textbook QFT on ``|0...0>``."""
    qc = QuantumCircuit(num_qubits, num_qubits, name="qft")
    for target in range(num_qubits):
        qc.h(target)
        for control in range(target + 1, num_qubits):
            qc.cp(np.pi / 2 ** (control - target), control, target)
    qc.measure(range(num_qubits), range(num_qubits))
    return qc


backend = BasicSimulator()

qisdebug.start()
for circuit in (bell(), ghz_circuit(), qft()):
    compiled = transpile(circuit, backend, optimization_level=1)
    counts = backend.run(compiled, shots=1000, seed_simulator=7).result().get_counts()
    print(f"{circuit.name}: {counts}")
path = qisdebug.end()
print(f"run file: {path}")
