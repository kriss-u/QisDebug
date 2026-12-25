"""Flip qubit 1 when qubit 0 is measured as 1."""

from qiskit import QuantumCircuit
from qiskit_aer import AerSimulator

qc = QuantumCircuit(2, 2)
qc.x(0)
qc.measure(0, 0)
with qc.if_test((qc.clbits[0], 1)):
    qc.x(1)
qc.measure(1, 1)

counts = AerSimulator(seed_simulator=1234).run(qc, shots=100).result().get_counts()
print("counts:", counts)
