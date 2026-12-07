"""Simulate a noisy Bell pair on a device-style basis and print its error rate."""

from qiskit import QuantumCircuit, transpile
from qiskit_aer import AerSimulator
from qiskit_aer.noise import NoiseModel, depolarizing_error

noise = NoiseModel()
noise.add_all_qubit_quantum_error(depolarizing_error(0.2, 2), ["ecr"])
simulator = AerSimulator(noise_model=noise, seed_simulator=1234)

qc = QuantumCircuit(2, 2)
qc.h(0)
qc.cx(0, 1)
qc.measure([0, 1], [0, 1])
device_circuit = transpile(qc, basis_gates=["ecr", "rz", "sx", "x"], seed_transpiler=1)

counts = simulator.run(device_circuit, shots=1000).result().get_counts()
errors = counts.get("01", 0) + counts.get("10", 0)
print("error rate:", errors / 1000)
