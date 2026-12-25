"""Transpile with Qiskit's own CX cancellation added to its preset pipeline."""

from qiskit import QuantumCircuit
from qiskit.circuit import Parameter
from qiskit.circuit.library import CXGate
from qiskit.providers.basic_provider import BasicSimulator
from qiskit.transpiler.passes import InverseCancellation
from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager

theta = Parameter("theta")
qc = QuantumCircuit(2, 2)
qc.h(0)
qc.cx(0, 1)
qc.ry(theta, 1)
qc.cx(0, 1)
qc.h(0)
qc.measure([0, 1], [0, 1])
pm = generate_preset_pass_manager(optimization_level=1, basis_gates=["cx", "rz", "sx", "x", "ry", "h"])
pm.init.append(InverseCancellation([CXGate()]))
isa = pm.run(qc)
counts = BasicSimulator().run(isa.assign_parameters({theta: 0.8}), shots=1000, seed_simulator=1234).result().get_counts()
print(f"counts={dict(sorted(counts.items()))}")
