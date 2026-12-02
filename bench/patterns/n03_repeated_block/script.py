"""Trotter steps of exp(-i t XX): each step changes basis with h, rotates, and changes back."""

from qiskit import QuantumCircuit
from qiskit.providers.basic_provider import BasicSimulator


def xx_step(qc, angle):
    """Apply exp(-i angle/2 XX) to qubits 0 and 1."""
    qc.h([0, 1])
    qc.cx(0, 1)
    qc.rz(angle, 1)
    qc.cx(0, 1)
    qc.h([0, 1])


qc = QuantumCircuit(2, 2)
for _ in range(4):
    xx_step(qc, 0.3)
qc.measure([0, 1], [0, 1])
counts = BasicSimulator().run(qc, shots=400, seed_simulator=1234).result().get_counts()
print(dict(sorted(counts.items())))
