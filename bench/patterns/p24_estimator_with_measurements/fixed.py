"""Sample a Bell pair, then estimate its <XX> correlation with the same circuit."""

from qiskit import QuantumCircuit
from qiskit.quantum_info import SparsePauliOp
from qiskit_aer.primitives import EstimatorV2, SamplerV2

qc = QuantumCircuit(2)
qc.h(0)
qc.cx(0, 1)
measured = qc.measure_all(inplace=False)

counts = SamplerV2(seed=1234).run([measured], shots=100).result()[0].data.meas.get_counts()
print("counts:", dict(sorted(counts.items())))

xx = SparsePauliOp("XX")
value = EstimatorV2().run([(qc, xx)]).result()[0].data.evs
print("<XX> =", round(float(value), 3))
