"""Read qubit 2 as the low bit and qubit 0 as the high bit of a marginal."""

from qiskit import QuantumCircuit
from qiskit.providers.basic_provider import BasicSimulator
from qiskit.result import marginal_counts

qc = QuantumCircuit(3, 3)
qc.x(0)
qc.measure(range(3), range(3))

counts = BasicSimulator().run(qc, shots=100, seed_simulator=1234).result().get_counts()
swapped = marginal_counts(counts, [2, 0])
print("qubit 0 high, qubit 2 low:", dict(swapped))
