"""Bugs4Q qiskit/25, buggy version: a Toffoli written for a basis-label order Qiskit does not use.

Ported to Qiskit 2 from Bugs4Q-Framework (Apache-2.0); see ../README.md.
"""

from qiskit import QuantumCircuit, transpile
from qiskit.providers.basic_provider import BasicSimulator

bit = 3
bit_lst = list(range(bit))
circuit = QuantumCircuit(bit, bit)
circuit.reset(0)
circuit.reset(1)
circuit.reset(2)
circuit.x(0)
circuit.x(1)
circuit.ccx(0, 1, 2)
circuit.barrier()
circuit.measure(bit_lst, bit_lst)
backend = BasicSimulator()
counts1 = backend.run(transpile(circuit, backend), seed_simulator=1234).result().get_counts()
print(counts1)
