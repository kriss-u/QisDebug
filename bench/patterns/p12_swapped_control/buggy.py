"""Entangle two qubits into a Bell pair and sample them."""

from qiskit import QuantumCircuit
from qiskit.providers.basic_provider import BasicSimulator

qc = QuantumCircuit(2, 2)
qc.h(0)
qc.cx(1, 0)
qc.measure([0, 1], [0, 1])
counts = BasicSimulator().run(qc, shots=1000, seed_simulator=1234).result().get_counts()
print(dict(sorted(counts.items())))
