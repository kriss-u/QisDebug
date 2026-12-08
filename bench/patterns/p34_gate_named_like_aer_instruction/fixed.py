"""Flip qubit 2 when qubits 0 and 1 are both 0, with the flip built as its own gate."""

from qiskit import QuantumCircuit, transpile
from qiskit_aer import AerSimulator

flip_if_zero = QuantumCircuit(3, name="flip_if_zero")
flip_if_zero.x([0, 1])
flip_if_zero.ccx(0, 1, 2)
flip_if_zero.x([0, 1])

qc = QuantumCircuit(3, 3)
qc.append(flip_if_zero.to_gate(), [0, 1, 2])
qc.measure([0, 1, 2], [0, 1, 2])
sim = AerSimulator(seed_simulator=1234)
print(sim.run(transpile(qc, sim), shots=100).result().get_counts())
