"""Load a one-qubit OpenQASM 2 program that applies X, run it and print the counts."""

from qiskit import QuantumCircuit
from qiskit.providers.basic_provider import BasicSimulator

PROGRAM = """OPENQASM 2.0;
include "qelib1.inc";
qreg q[1];
creg c[1];
x q[0];
measure q -> c;"""

qc = QuantumCircuit(1, 1)
qc.from_qasm_str(PROGRAM)
qc.measure(0, 0)
counts = BasicSimulator().run(qc, shots=100, seed_simulator=1234).result().get_counts()
print(dict(counts))
