"""Estimate how often a Bell pair's two qubits agree."""

from qiskit import QuantumCircuit
from qiskit.providers.basic_provider import BasicSimulator

qc = QuantumCircuit(2, 2)
qc.h(0)
qc.cx(0, 1)
qc.measure([0, 1], [0, 1])
counts = BasicSimulator().run(qc, shots=1000, seed_simulator=1234).result().get_counts()
agree = (counts.get("00", 0) + counts.get("11", 0)) / 1000
print(f"agree={agree:.2f}")
