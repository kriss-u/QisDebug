"""Prepare a Bell pair and estimate <ZZ> with an Estimator."""

from qiskit import QuantumCircuit, transpile
from qiskit.primitives import StatevectorEstimator
from qiskit.quantum_info import SparsePauliOp

qc = QuantumCircuit(2)
qc.h(0)
isa = transpile(qc, seed_transpiler=1)
qc.cx(0, 1)
result = StatevectorEstimator().run([(isa, SparsePauliOp("ZZ"))]).result()
print(f"<ZZ>={float(result[0].data.evs):.2f}")
