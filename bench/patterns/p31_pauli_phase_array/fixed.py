"""Build the term -ZZ from its symplectic form and estimate it from Bell-pair samples."""

import numpy as np
from qiskit import QuantumCircuit
from qiskit.primitives import StatevectorSampler
from qiskit.quantum_info import Pauli

z = np.array([True, True])
x = np.array([False, False])
phases = np.array([0, 2])
term = Pauli((z, x, int(phases[1])))
qc = QuantumCircuit(2)
qc.h(0)
qc.cx(0, 1)
qc.measure_all()
counts = StatevectorSampler(seed=1234).run([qc], shots=100).result()[0].data.meas.get_counts()
diagonal = np.diag(term.to_matrix()).real
print("<-ZZ>:", sum(diagonal[int(key, 2)] * n for key, n in counts.items()) / 100)
