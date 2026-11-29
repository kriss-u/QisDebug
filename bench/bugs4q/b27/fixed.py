"""Bugs4Q qiskit/27, fixed version: a hand-written inverse QFT with the swaps in the wrong place.

Ported to Qiskit 2 from Bugs4Q-Framework (Apache-2.0); see ../README.md.
"""

from math import pi, pow

from qiskit import ClassicalRegister, QuantumCircuit, QuantumRegister, transpile
from qiskit.providers.basic_provider import BasicSimulator


def QFT(n, inverse=False):
    """This function returns a circuit implementing the (inverse) QFT."""
    circuit = QuantumCircuit(n, name="IQFT" if inverse else "QFT")
    for i in range(int(n / 2)):
        circuit.swap(i, n - 1 - i)
    for i in range(n):
        circuit.h(i)
        for j in range(i + 1, n, 1):
            circuit.cp(-pi / pow(2, j - i), j, i)
    if inverse:
        circuit = circuit.inverse()
    return circuit


n = 3
qin = QuantumRegister(n)
cr = ClassicalRegister(n)
circuit = QuantumCircuit(qin, cr)

circuit.h(qin)
circuit.z(qin[2])
circuit.s(qin[1])
circuit.z(qin[0])
circuit.t(qin[0])
iqft = QFT(n, inverse=True)
circuit.compose(iqft, inplace=True)
circuit.measure(qin, cr)

backend = BasicSimulator()
result = backend.run(transpile(circuit, backend), shots=500, seed_simulator=1234).result()
counts = result.get_counts()
print(counts)
