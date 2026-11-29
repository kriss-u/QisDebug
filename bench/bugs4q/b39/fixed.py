"""Bugs4Q qiskit/39, fixed version: only controlled gates on qubits left in |0>, so the circuit does nothing.

Ported to Qiskit 2 from Bugs4Q-Framework (Apache-2.0); see ../README.md.
"""

from qiskit import QuantumCircuit, transpile
from qiskit.providers.basic_provider import BasicSimulator

qc = QuantumCircuit(4, 4)
for i in range(4):
    qc.h(i)
qc.cx(3, 1)
qc.cx(1, 0)
qc.cx(0, 1)
qc.ccx(3, 2, 1)
qc.cx(1, 2)
qc.cx(3, 2)
qc.measure(0, 0)
qc.measure(1, 1)
qc.measure(2, 2)
qc.measure(3, 3)
backend = BasicSimulator()
job = backend.run(transpile(qc, backend), shots=1024, seed_simulator=1234)
result = job.result()
count = result.get_counts()
print(count)
