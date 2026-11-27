"""Encode k=1 in the Fourier basis on three qubits and read it back."""

import numpy as np
from qiskit import QuantumCircuit
from qiskit.providers.basic_provider import BasicSimulator


def fourier_state(qc: QuantumCircuit, k: int) -> None:
    """Prepare the QFT of basis state |k> on all qubits of ``qc``."""
    n = qc.num_qubits
    for j in range(n):
        qc.h(j)
        qc.p(2 * np.pi * k * 2**j / 2**n, j)


def inverse_qft(qc: QuantumCircuit) -> None:
    """Apply the inverse QFT to all qubits of ``qc``."""
    n = qc.num_qubits
    for j in range(n // 2):
        qc.swap(j, n - 1 - j)
    for j in range(n):
        for m in range(j):
            qc.cp(-np.pi / 2 ** (j - m), m, j)
        qc.h(j)


qc = QuantumCircuit(3, 3)
fourier_state(qc, 1)
inverse_qft(qc)
qc.measure(range(3), range(3))
counts = BasicSimulator().run(qc, shots=1000, seed_simulator=1234).result().get_counts()
print(dict(sorted(counts.items())))
