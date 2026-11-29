"""Bugs4Q qiskit/27, buggy version: a hand-written inverse QFT with the swaps in the wrong place.

Ported to Qiskit 2 from Bugs4Q-Framework (Apache-2.0); see ../README.md.
"""

from math import pi, pow

from qiskit import ClassicalRegister, QuantumCircuit, QuantumRegister, transpile
from qiskit.providers.basic_provider import BasicSimulator


def IQFT(circuit, qin, n):
    for i in range(int(n / 2)):
        circuit.swap(qin[i], qin[n - 1 - i])
    for i in range(n):
        circuit.h(qin[i])
        for j in range(i + 1, n, 1):
            circuit.cp(-pi / pow(2, j - i), qin[j], qin[i])


n = 3
qin = QuantumRegister(n)
cr = ClassicalRegister(n)
circuit = QuantumCircuit(qin, cr, name="Inverse_Quantum_Fourier_Transform")

circuit.h(qin)
circuit.z(qin[2])
circuit.s(qin[1])
circuit.z(qin[0])
circuit.t(qin[0])

IQFT(circuit, qin, n)
circuit.measure(qin, cr)

backend = BasicSimulator()
result = backend.run(transpile(circuit, backend), shots=500, seed_simulator=1234).result()
counts = result.get_counts()
print(counts)
