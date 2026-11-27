"""Flip qubit 0 and report how often it reads 1 while qubit 1 reads 0."""

from qiskit import QuantumCircuit
from qiskit.providers.basic_provider import BasicSimulator

qc = QuantumCircuit(2, 2)
qc.x(0)
qc.measure([0, 1], [0, 1])
counts = BasicSimulator().run(qc, shots=1000, seed_simulator=1234).result().get_counts()
p_q0_one = counts.get("01", 0) / 1000
print(f"p(q0=1, q1=0)={p_q0_one:.2f}")
