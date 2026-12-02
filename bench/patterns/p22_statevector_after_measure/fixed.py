"""Make a Bell state, count it, and print the state from a copy without the measurements."""

from qiskit import QuantumCircuit
from qiskit_aer import Aer

qc = QuantumCircuit(2, 2)
qc.h(0)
qc.cx(0, 1)
qc.measure([0, 1], [0, 1])
backend = Aer.get_backend("statevector_simulator")
result = backend.run(qc, shots=200, seed_simulator=7).result()
print("counts:", result.get_counts())
state = backend.run(qc.remove_final_measurements(inplace=False)).result().get_statevector()
print("state:", state.draw("text"))
