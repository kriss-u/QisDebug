"""Prepare a swapped Bell pair, measure it, and transpile it for a 5-qubit device."""

from qiskit import QuantumCircuit, transpile
from qiskit.providers.fake_provider import GenericBackendV2

device = GenericBackendV2(num_qubits=5, seed=1234)
qc = QuantumCircuit(2, 2)
qc.h(0)
qc.cx(0, 1)
qc.swap(0, 1)
qc.measure([0, 1], [0, 1])
qc.x(0)
isa = transpile(qc, device, seed_transpiler=1234)
print("order:", " ".join(instruction.operation.name for instruction in isa.data))
