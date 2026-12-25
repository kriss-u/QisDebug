"""Sweep the angle of a controlled rotation and estimate <Z> on its target."""

from math import pi

from qiskit import QuantumCircuit, transpile
from qiskit.circuit import Parameter
from qiskit.quantum_info import SparsePauliOp
from qiskit_aer.primitives import EstimatorV2

phi, theta = Parameter("phi"), Parameter("theta")
qc = QuantumCircuit(2)
qc.ry(phi, 0)
qc.cry(theta, 0, 1)

isa = transpile(qc, basis_gates=["cx", "u"], optimization_level=0)
z_target = SparsePauliOp("ZI")
angles = [[pi, 0.0], [pi, pi / 2], [pi, pi]]
values = EstimatorV2().run([(isa, z_target, angles)]).result()[0].data.evs
print("<Z>:", [round(float(value), 3) + 0.0 for value in values])
