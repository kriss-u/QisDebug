"""Give one X gate its own noise by naming it, and run on a noisy Aer simulator."""

from qiskit import QuantumCircuit, transpile
from qiskit.circuit.library import XGate
from qiskit_aer import AerSimulator
from qiskit_aer.noise import NoiseModel, depolarizing_error

slow_x = XGate().to_mutable()
slow_x.name = "slow_x"
noise = NoiseModel()
noise.add_quantum_error(depolarizing_error(0.5, 1), "slow_x", [0])
qc = QuantumCircuit(1, 1)
qc.append(slow_x, [0])
qc.measure(0, 0)
sim = AerSimulator(noise_model=noise, seed_simulator=1234)
print(sim.run(transpile(qc, sim), shots=200).result().get_counts())
