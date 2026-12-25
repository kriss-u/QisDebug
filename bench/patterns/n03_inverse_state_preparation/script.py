"""Prepare a state and undo it with the preparation's inverse."""

import numpy as np
from qiskit import QuantumCircuit, transpile
from qiskit.circuit.library import StatePreparation
from qiskit.providers.basic_provider import BasicSimulator

preparation = StatePreparation(np.sqrt([0.1, 0.2, 0.3, 0.4]))
qc = QuantumCircuit(2)
qc.append(preparation, [0, 1])
qc.append(preparation.inverse(), [0, 1])
qc.measure_all()

backend = BasicSimulator()
counts = backend.run(transpile(qc, backend), shots=100, seed_simulator=1234).result().get_counts()
print("counts:", counts)
