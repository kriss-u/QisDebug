"""Run a three-qubit GHZ circuit on a device-like backend."""

from qiskit import QuantumCircuit, transpile
from qiskit.providers.fake_provider import GenericBackendV2

line_device = GenericBackendV2(3, coupling_map=[[0, 1], [1, 0], [1, 2], [2, 1]], seed=1)
other_device = GenericBackendV2(3, coupling_map=[[0, 2], [2, 0], [2, 1], [1, 2]], seed=1)
qc = QuantumCircuit(3, 3)
qc.h(0)
qc.cx(0, 1)
qc.cx(1, 2)
qc.measure(range(3), range(3))
isa = transpile(qc, other_device, seed_transpiler=3)
counts = other_device.run(isa, shots=1000, seed_simulator=1234).result().get_counts()
print(f"outcomes={len(counts)}")
