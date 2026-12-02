"""Make a Bell state, count it, and print the state the simulator reports."""

from qiskit import QuantumCircuit
from qiskit_aer import Aer

qc = QuantumCircuit(2, 2)
qc.h(0)
qc.cx(0, 1)
qc.measure([0, 1], [0, 1])
result = Aer.get_backend("statevector_simulator").run(qc, shots=200, seed_simulator=7).result()
print("counts:", result.get_counts())
print("state:", result.get_statevector().draw("text"))
