"""Mark |11> with a phase through a helper qubit, then interfere and measure."""

from qiskit import QuantumCircuit
from qiskit.providers.basic_provider import BasicSimulator

qc = QuantumCircuit(3, 2)
qc.h([0, 1])
qc.ccx(0, 1, 2)
qc.z(2)
qc.ccx(0, 1, 2)
qc.h([0, 1])
qc.measure([0, 1], [0, 1])
counts = BasicSimulator().run(qc, shots=400, seed_simulator=1234).result().get_counts()
print(dict(sorted(counts.items())))
