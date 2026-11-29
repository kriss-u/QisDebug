"""Bugs4Q qiskit/31, buggy version: counts read left to right as qubit 0 first.

Ported to Qiskit 2 from Bugs4Q-Framework (Apache-2.0); see ../README.md.
"""

from qiskit import QuantumCircuit, transpile
from qiskit.providers.basic_provider import BasicSimulator

simulator = BasicSimulator()

# Create a Quantum Circuit acting on the q register
circuit = QuantumCircuit(3, 3)

# Add a X gate on qubit 0
circuit.x(0)

# Add a CX (CNOT) gate on control qubit 0 and target qubit 1
circuit.cx(0, 1)

circuit.barrier()
# Map the quantum measurement to the classical bits
circuit.measure([0, 1, 2], [0, 1, 2])

job = simulator.run(transpile(circuit, simulator), shots=1000, seed_simulator=1234)
result = job.result()
counts = result.get_counts()
print("\nTotal count:", counts)
