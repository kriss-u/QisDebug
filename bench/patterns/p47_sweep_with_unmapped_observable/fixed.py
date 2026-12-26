"""Sweep an angle and estimate <Z> of qubit 0, which transpiling places on qubit 2."""

from qiskit import QuantumCircuit, transpile
from qiskit.circuit import Parameter
from qiskit.primitives import StatevectorEstimator
from qiskit.quantum_info import SparsePauliOp

theta = Parameter("theta")
qc = QuantumCircuit(2)
qc.ry(theta, 0)
qc.cx(0, 1)
isa = transpile(qc, coupling_map=[[0, 1], [1, 2]], basis_gates=["cx", "rz", "sx", "x"],
                initial_layout=[2, 1], seed_transpiler=1234)
observable = SparsePauliOp("IZ").apply_layout(isa.layout)
estimator = StatevectorEstimator()
for angle in (0.0, 1.0, 3.1416):
    bound = isa.assign_parameters({theta: angle})
    value = estimator.run([(bound, observable)]).result()[0].data.evs
    print(f"theta={angle:.2f}: <Z0> = {float(value):.3f}")
