"""Bugs4Q qiskit/17, buggy version: qubits measured into classical bits in an order the user did not intend.

Ported to Qiskit 2 from Bugs4Q-Framework (Apache-2.0); see ../README.md.
"""

from qiskit import ClassicalRegister, QuantumCircuit, QuantumRegister, transpile
from qiskit.providers.basic_provider import BasicSimulator

n = 3
q = QuantumRegister(n)
c = ClassicalRegister(n)
qc = QuantumCircuit(q, c, name="circuit")
qc.x(0)
qc.measure([1, 0, 2], [1, 0, 2])
backend = BasicSimulator()
res_SV = backend.run(transpile([qc], backend), shots=1, seed_simulator=1234).result()
print("counts = " + str(res_SV.get_counts()))
