"""Rotate both qubits by theta = pi with one parametrised layer, and sample on Aer."""

import numpy as np
from qiskit import QuantumCircuit, transpile
from qiskit.circuit import Parameter
from qiskit_aer import AerSimulator
from qiskit_aer.primitives import SamplerV2

theta = Parameter("theta")
layer = QuantumCircuit(2, name="ry_layer")
layer.ry(theta, [0, 1])

qc = QuantumCircuit(2)
qc.append(layer.to_gate(), [0, 1])
qc.measure_all()
isa = transpile(qc, AerSimulator())
result = SamplerV2(seed=1234).run([(isa, [np.pi])], shots=100).result()
print(result[0].data.meas.get_counts())
