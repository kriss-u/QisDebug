"""Flip qubit 0 and estimate <Z> on it after transpiling for a device."""

from qiskit import QuantumCircuit, transpile
from qiskit.primitives import StatevectorEstimator
from qiskit.providers.fake_provider import GenericBackendV2
from qiskit.quantum_info import SparsePauliOp

device = GenericBackendV2(2, coupling_map=[[0, 1], [1, 0]], seed=2)
qc = QuantumCircuit(2)
qc.x(0)
isa = transpile(qc, device, initial_layout=[1, 0], seed_transpiler=1)
observable = SparsePauliOp("IZ")
result = StatevectorEstimator().run([(isa, observable.apply_layout(isa.layout))]).result()
print(f"<Z0>={float(result[0].data.evs):.2f}")
