"""Keep the two-qubit part -ZZ of the observable -IZZ and estimate it on a Bell pair."""

from qiskit import QuantumCircuit
from qiskit.primitives import StatevectorEstimator
from qiskit.quantum_info import Pauli

full = Pauli("-IZZ")
observable = full.delete([2])
qc = QuantumCircuit(2)
qc.h(0)
qc.cx(0, 1)
result = StatevectorEstimator().run([(qc, observable)]).result()
print("<-ZZ>:", float(result[0].data.evs))
