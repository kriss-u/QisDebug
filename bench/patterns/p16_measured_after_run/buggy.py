"""Teleport |1> from qubit 0 to qubit 2, then read qubit 2's classical bit."""

from qiskit import QuantumCircuit
from qiskit.providers.basic_provider import BasicSimulator

qc = QuantumCircuit(3, 3)
qc.x(0)
qc.h(1)
qc.cx(1, 2)
qc.cx(0, 1)
qc.h(0)
qc.measure([0, 1], [0, 1])
qc.cx(1, 2)
qc.cz(0, 2)
counts = BasicSimulator().run(qc, shots=100, seed_simulator=1234).result().get_counts()
qc.measure(2, 2)
print("qubit 2 read 1:", sum(n for key, n in counts.items() if key[0] == "1"), "of 100")
