"""Bugs4Q qiskit/5, buggy version: `from_qasm_str` called on an instance; its result is thrown away.

Ported to Qiskit 2 from Bugs4Q-Framework (Apache-2.0); see ../README.md.
"""

from qiskit import QuantumCircuit, qasm2

qasm = '''OPENQASM 2.0;
include "qelib1.inc";
qreg q[1];
creg c[1];
measure q -> c;'''
qc = QuantumCircuit()
qc.from_qasm_str(qasm)

print(qasm2.dumps(qc))
