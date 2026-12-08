"""Two-qubit Grover search for |01⟩ on a device, with the oracle built as its own gate."""

from qiskit import QuantumCircuit, transpile
from qiskit.providers.fake_provider import GenericBackendV2

oracle = QuantumCircuit(2, name="oracle")
oracle.x(1)
oracle.cz(0, 1)
oracle.x(1)

grover = QuantumCircuit(2, 2)
grover.h([0, 1])
grover.append(oracle.to_gate(), [0, 1])
grover.h([0, 1])
grover.x([0, 1])
grover.cz(0, 1)
grover.x([0, 1])
grover.h([0, 1])
grover.measure([0, 1], [0, 1])
device = GenericBackendV2(2, seed=1234)
isa = transpile(grover, device, seed_transpiler=1234)
print(device.run(isa, shots=200, seed_simulator=1234).result().get_counts())
