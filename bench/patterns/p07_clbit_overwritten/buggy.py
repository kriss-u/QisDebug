"""Measure a superposed qubit and a flipped qubit into two classical bits."""

from qiskit import QuantumCircuit
from qiskit.providers.basic_provider import BasicSimulator

qc = QuantumCircuit(2, 2)
qc.h(0)
qc.x(1)
qc.measure(0, 0)
qc.measure(1, 0)
counts = BasicSimulator().run(qc, shots=1000, seed_simulator=1234).result().get_counts()
print(dict(sorted(counts.items())))
