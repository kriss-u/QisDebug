"""Bugs4Q qiskit/34, fixed version: a basis label written with qubit 0 on the left.

Ported to Qiskit 2 from Bugs4Q-Framework (Apache-2.0); see ../README.md.
"""

from qiskit.quantum_info import Statevector

sv = Statevector.from_label("10")
print(sv)
