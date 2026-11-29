"""Prepare the three-qubit W state with a helper and sample it (the helper refactored: same outcomes)."""

import numpy as np
from qiskit import QuantumCircuit
from qiskit.providers.basic_provider import BasicSimulator


def spread(qc: QuantumCircuit, source: int, target: int, angle: float) -> None:
    """Move part of the excitation on ``source`` to ``target``."""
    qc.cry(angle, source, target)
    qc.h(source)
    qc.cz(target, source)
    qc.h(source)


qc = QuantumCircuit(3, 3, name="w_state")
qc.x(0)
spread(qc, 0, 1, 2 * np.arccos(np.sqrt(1 / 3)))
spread(qc, 1, 2, np.pi / 2)
qc.measure(range(3), range(3))
counts = BasicSimulator().run(qc, shots=2000, seed_simulator=7).result().get_counts()
print(f"counts={dict(sorted(counts.items()))}")
