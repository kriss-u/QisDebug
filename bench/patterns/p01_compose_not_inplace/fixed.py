"""Build a Bell pair from a helper subcircuit, then measure it."""

from qiskit import QuantumCircuit
from qiskit.providers.basic_provider import BasicSimulator


def bell_pair() -> QuantumCircuit:
    """Return a two-qubit subcircuit that entangles qubits 0 and 1."""
    sub = QuantumCircuit(2)
    sub.h(0)
    sub.cx(0, 1)
    return sub


qc = QuantumCircuit(2, 2)
qc.compose(bell_pair(), inplace=True)
qc.measure([0, 1], [0, 1])
counts = BasicSimulator().run(qc, shots=1000, seed_simulator=1234).result().get_counts()
print(dict(sorted(counts.items())))
