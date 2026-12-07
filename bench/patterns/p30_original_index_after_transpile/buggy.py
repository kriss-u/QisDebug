"""Transpile a Bell pair for a 5-qubit device, then measure it and count agreements."""

from qiskit import QuantumCircuit, transpile
from qiskit.providers.basic_provider import BasicSimulator
from qiskit.providers.fake_provider import GenericBackendV2

device = GenericBackendV2(num_qubits=5, seed=1234)
qc = QuantumCircuit(2, 2)
qc.h(0)
qc.cx(0, 1)
isa = transpile(qc, device, initial_layout=[3, 4], seed_transpiler=1234)
isa.measure([0, 1], [0, 1])
counts = BasicSimulator().run(isa, shots=200, seed_simulator=1234).result().get_counts()
print("counts:", dict(sorted(counts.items())))
