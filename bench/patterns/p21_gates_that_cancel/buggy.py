"""Prepare a two-qubit graph state with a helper, then measure it in the X basis."""

from qiskit import QuantumCircuit
from qiskit.providers.basic_provider import BasicSimulator


def plus_states(qc, qubits):
    """Put each qubit in |+>."""
    for qubit in qubits:
        qc.h(qubit)


qc = QuantumCircuit(2, 2)
plus_states(qc, [0, 1])
qc.h(0)
qc.cz(0, 1)
qc.h([0, 1])
qc.measure([0, 1], [0, 1])
counts = BasicSimulator().run(qc, shots=400, seed_simulator=1234).result().get_counts()
print(dict(sorted(counts.items())))
