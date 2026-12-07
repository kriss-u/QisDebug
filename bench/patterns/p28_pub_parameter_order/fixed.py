"""Rotate a qubit to |1⟩ with theta = pi, add a phase phi = 0, and sample it."""

import numpy as np
from qiskit import QuantumCircuit
from qiskit.circuit import Parameter
from qiskit.primitives import StatevectorSampler

theta = Parameter("theta")
phi = Parameter("phi")
qc = QuantumCircuit(1)
qc.ry(theta, 0)
qc.rz(phi, 0)
qc.measure_all()
result = StatevectorSampler(seed=1234).run([(qc, {theta: np.pi, phi: 0.0})], shots=100).result()
print("counts:", result[0].data.meas.get_counts())
