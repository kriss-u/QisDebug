"""Bugs4Q qiskit/26, fixed version: `h` where `x` was meant, giving four outcomes instead of two.

Ported to Qiskit 2 from Bugs4Q-Framework (Apache-2.0); see ../README.md.
"""

from qiskit import QuantumCircuit, transpile
from qiskit.providers.basic_provider import BasicSimulator

circuit = QuantumCircuit(2)
circuit.h(0)
circuit.x(1)
circuit.cx(0, 1)
circuit.measure_all()

backend = BasicSimulator()
job_sim = backend.run(transpile(circuit, backend), shots=1024, seed_simulator=1234)
result_sim = job_sim.result()

counts = result_sim.get_counts()
print(counts)
