"""Rotate a qubit by theta and phase it by alpha, then measure."""

import numpy as np
from qiskit import QuantumCircuit
from qiskit.circuit import Parameter
from qiskit.providers.basic_provider import BasicSimulator

theta = Parameter("theta")
alpha = Parameter("alpha")
qc = QuantumCircuit(1, 1)
qc.ry(theta, 0)
qc.rz(alpha, 0)
qc.measure(0, 0)
bound = qc.assign_parameters({theta: np.pi, alpha: 0.0})
counts = BasicSimulator().run(bound, shots=1000, seed_simulator=1234).result().get_counts()
print(dict(sorted(counts.items())))
