"""Flip a flag qubit only for the input a=1, b=0 (a on qubit 0, b on qubit 1)."""

from qiskit import QuantumCircuit
from qiskit.circuit.library import MCXGate
from qiskit.primitives import StatevectorSampler

qc = QuantumCircuit(3, 1)
qc.x(0)
qc.append(MCXGate(2, ctrl_state="10"), [0, 1, 2])
qc.measure(2, 0)
counts = StatevectorSampler(seed=1234).run([qc], shots=100).result()[0].data.c.get_counts()
print("flag:", counts)
