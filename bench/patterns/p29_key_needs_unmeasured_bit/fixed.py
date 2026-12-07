"""Prepare a three-qubit GHZ state and count how often all three qubits read 1."""

from qiskit import QuantumCircuit
from qiskit.providers.basic_provider import BasicSimulator

qc = QuantumCircuit(3, 3)
qc.h(0)
qc.cx(0, 1)
qc.cx(1, 2)
qc.measure([0, 1, 2], [0, 1, 2])
counts = BasicSimulator().run(qc, shots=200, seed_simulator=1234).result().get_counts()
print("all ones:", counts.get("111", 0), "of 200")
