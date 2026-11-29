"""Bugs4Q qiskit/21, buggy version: the teleported qubit is measured only after the circuit has run.

Ported to Qiskit 2 from Bugs4Q-Framework (Apache-2.0); see ../README.md.
"""

from qiskit import QuantumCircuit, transpile
from qiskit.providers.basic_provider import BasicSimulator

qc = QuantumCircuit(3, 3)

qc.x(0)  # q -> 1
qc.barrier()

qc.h(1)
qc.cx(1, 2)
qc.barrier()
# Next, apply the teleportation protocol.
qc.cx(0, 1)
qc.h(0)
qc.barrier()
# We measure these qubits and use the classical results to perform an operation
qc.measure(0, 0)
qc.measure(1, 1)
qc.cx(1, 2)
qc.cz(0, 2)
backend = BasicSimulator()
job = backend.run(transpile(qc, backend), shots=1, memory=True, seed_simulator=1234).result()
result = job.get_memory()[0]
qc.measure(2, 2)
print(job.get_memory()[0])  # q = 0
