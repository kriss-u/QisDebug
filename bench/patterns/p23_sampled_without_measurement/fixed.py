"""Sample a Bell pair and print how often the two bits agree."""

from qiskit import QuantumCircuit
from qiskit.primitives import StatevectorSampler


def bell_pair() -> QuantumCircuit:
    """Return a circuit that entangles two qubits."""
    qc = QuantumCircuit(2, 2)
    qc.h(0)
    qc.cx(0, 1)
    qc.measure([0, 1], [0, 1])
    return qc


job = StatevectorSampler(seed=1234).run([bell_pair()], shots=100)
counts = job.result()[0].data.c.get_counts()
print("counts:", dict(sorted(counts.items())))
