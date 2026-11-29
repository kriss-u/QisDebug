"""Bugs4Q qiskit/12, fixed version: `measure_all()` on a circuit that already has a classical register.

Ported to Qiskit 2 from Bugs4Q-Framework (Apache-2.0); see ../README.md.
"""

from qiskit import ClassicalRegister, QuantumCircuit, QuantumRegister, transpile
from qiskit.providers.basic_provider import BasicSimulator

qr = QuantumRegister(2, name="qreg")
cr = ClassicalRegister(2, name="creg")
qc = QuantumCircuit(qr, cr)
qc.h(qr)
qc.measure(qc.qubits, qc.clbits)

bkd = BasicSimulator()
res = bkd.run(transpile(qc, bkd), seed_simulator=1234).result()
print(res.get_counts())
