"""Put three qubits into uniform superposition and sample them."""

from qiskit import QuantumCircuit
from qiskit.providers.basic_provider import BasicSimulator

n = 3
qc = QuantumCircuit(n, n)
for i in range(n - 1):
    qc.h(i)
qc.measure(range(n), range(n))
counts = BasicSimulator().run(qc, shots=1000, seed_simulator=1234).result().get_counts()
print(f"distinct outcomes={len(counts)}")
