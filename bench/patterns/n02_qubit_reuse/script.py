"""Measure a qubit, reset it, and reuse it for a second measurement."""

from qiskit import QuantumCircuit
from qiskit.providers.basic_provider import BasicSimulator

qc = QuantumCircuit(1, 2)
qc.h(0)
qc.measure(0, 0)
qc.reset(0)
qc.x(0)
qc.measure(0, 1)
counts = BasicSimulator().run(qc, shots=1000, seed_simulator=1234).result().get_counts()
print(dict(sorted(counts.items())))
