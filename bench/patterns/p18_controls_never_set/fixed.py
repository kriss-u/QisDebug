"""Spread a superposition over four qubits with controlled gates, then measure."""

from qiskit import QuantumCircuit
from qiskit.providers.basic_provider import BasicSimulator

qc = QuantumCircuit(4, 4)
qc.h([2, 3])
qc.cx(3, 1)
qc.cx(1, 0)
qc.ccx(3, 2, 1)
qc.cx(3, 2)
qc.measure(range(4), range(4))
counts = BasicSimulator().run(qc, shots=400, seed_simulator=1234).result().get_counts()
print(len(counts), "distinct outcomes")
