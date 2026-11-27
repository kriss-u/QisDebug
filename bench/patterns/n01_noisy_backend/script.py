"""Sample a Bell pair on a noisy simulator built from a device-like backend."""

from qiskit import QuantumCircuit, transpile
from qiskit.providers.fake_provider import GenericBackendV2
from qiskit_aer import AerSimulator

device = GenericBackendV2(2, coupling_map=[[0, 1], [1, 0]], seed=3)
noisy = AerSimulator.from_backend(device, seed_simulator=1234)
qc = QuantumCircuit(2, 2)
qc.h(0)
qc.cx(0, 1)
qc.measure([0, 1], [0, 1])
counts = noisy.run(transpile(qc, noisy, seed_transpiler=1), shots=1000).result().get_counts()
print(f"p(11)={counts.get('11', 0) / 1000:.2f}")
