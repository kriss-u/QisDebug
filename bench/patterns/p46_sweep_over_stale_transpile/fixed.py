"""Sweep an angle over a transpiled circuit and print how often qubit 1 reads 1."""

from qiskit import QuantumCircuit, transpile
from qiskit.circuit import Parameter
from qiskit.providers.basic_provider import BasicSimulator

theta = Parameter("theta")
backend = BasicSimulator()
qc = QuantumCircuit(2, 2)
qc.ry(theta, 0)
qc.measure(0, 0)
qc.x(1)
qc.measure(1, 1)
isa = transpile(qc, backend)
for angle in (0.0, 1.5708, 3.1416):
    bound = isa.assign_parameters({theta: angle})
    counts = backend.run(bound, shots=100, seed_simulator=1234).result().get_counts()
    print(f"theta={angle:.2f}: qubit 1 read 1 in", sum(n for k, n in counts.items() if k[0] == "1"))
