"""Bugs4Q qiskit/30, fixed version: Grover helper qubits reset while still entangled, instead of uncomputed.

Ported to Qiskit 2 from Bugs4Q-Framework (Apache-2.0); see ../README.md.
"""

from qiskit import ClassicalRegister, QuantumCircuit, QuantumRegister, transpile
from qiskit.providers.basic_provider import BasicSimulator

# Initialize circuit
m_qubit = QuantumRegister(1)
search_register = QuantumRegister(4)
result_register = ClassicalRegister(4)
ancillaries = QuantumRegister(3)
circuit = QuantumCircuit(search_register, result_register, m_qubit, ancillaries)

# Put M qubit into 1-superposition
circuit.x(m_qubit)
circuit.h(m_qubit)

# Put search qubits into superposition
circuit.h(search_register)

for _ in range(2):

    # Encode S1 * !S2 * S3
    circuit.x(search_register[2])
    circuit.ccx(search_register[1], search_register[2], ancillaries[0])
    circuit.ccx(search_register[3], ancillaries[0], ancillaries[1])

    # Encode S0 * S1
    circuit.ccx(search_register[0], search_register[1], ancillaries[2])

    # Encode oracle ((S0 * S1) + (S1 * !S2 * S3))
    circuit.x(ancillaries)
    circuit.ccx(ancillaries[1], ancillaries[2], m_qubit[0])
    circuit.x(m_qubit)

    # Return ancillaries to 0s so they can be used later
    circuit.x(ancillaries)
    circuit.ccx(search_register[0], search_register[1], ancillaries[2])
    circuit.ccx(search_register[3], ancillaries[0], ancillaries[1])
    circuit.ccx(search_register[1], search_register[2], ancillaries[0])
    circuit.x(search_register[2])

    # Do rotation about the average
    circuit.h(search_register)
    circuit.x(search_register)
    circuit.ccx(search_register[0], search_register[1], ancillaries[0])
    circuit.ccx(search_register[2], ancillaries[0], ancillaries[1])
    circuit.ccx(search_register[3], ancillaries[1], m_qubit[0])
    circuit.x(search_register)
    circuit.x(m_qubit)

    # Return ancillaries to 0s for use later
    circuit.ccx(search_register[2], ancillaries[0], ancillaries[1])
    circuit.ccx(search_register[0], search_register[1], ancillaries[0])
    circuit.h(search_register)

    # Reset ancillaries for use later
    circuit.reset(ancillaries)

circuit.measure(search_register, result_register)

backend_sim = BasicSimulator()
job_sim = backend_sim.run(transpile(circuit, backend_sim), shots=1024, seed_simulator=1234)
result_sim = job_sim.result()
print(result_sim.get_counts())
