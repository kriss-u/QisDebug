"""Estimate a Hamiltonian whose terms get their weights from a list."""

from math import isclose, cos

from qiskit import QuantumCircuit
from qiskit.circuit import ParameterVector
from qiskit.primitives import StatevectorEstimator
from qiskit.quantum_info import SparsePauliOp

TERMS = 8
weights = ParameterVector("w", TERMS)
labels = ["I" * (TERMS - 1 - k) + "Z" + "I" * k for k in range(TERMS)]
hamiltonian = SparsePauliOp(labels, [1 * weight for weight in weights])
values = [float(k) for k in range(TERMS)]
bound = hamiltonian.assign_parameters(dict(zip(weights, values)))

# Qiskit 2.0 and 2.1 leave the bound coefficients as objects, which the Estimator refuses.
bound = SparsePauliOp(bound.paulis, bound.coeffs.astype(complex))
qc = QuantumCircuit(TERMS)
for k in range(TERMS):
    qc.ry(0.3 * k, k)
energy = float(StatevectorEstimator().run([(qc, bound)]).result()[0].data.evs)
print("energy is right:", isclose(energy, sum(k * cos(0.3 * k) for k in range(TERMS))))
