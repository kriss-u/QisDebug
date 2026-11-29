"""Bugs4Q qiskit/8, fixed version: `crz` with control and target swapped.

Ported to Qiskit 2 from Bugs4Q-Framework (Apache-2.0); see ../README.md.
"""

from math import pi

import numpy as np
from qiskit import QuantumCircuit, QuantumRegister
from qiskit.quantum_info.operators import Operator

circ = QuantumCircuit(3)
circ.crz(pi / 2, 0, 1)
circ.crz(pi / 4, 0, 2)
U = Operator(circ)

qae = QuantumRegister(2, "qae")
reg_b = QuantumRegister(2, "b")
qc = QuantumCircuit(qae, reg_b)
qc.append(U, [qae[0], reg_b[0], reg_b[1]])
uni = Operator(qc)
print(np.round(uni.data, 1))
