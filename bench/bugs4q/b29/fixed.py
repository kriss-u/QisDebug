"""Bugs4Q qiskit/29, fixed version: an inverse QFT with the wrong rotation targets and no swaps.

Ported to Qiskit 2 from Bugs4Q-Framework (Apache-2.0); see ../README.md.
"""

import math

from qiskit import ClassicalRegister, QuantumCircuit, QuantumRegister, transpile
from qiskit.providers.basic_provider import BasicSimulator


def qft_dagger(circ, q, n):
    """n-qubit inverse QFT on q in circ."""
    for i in range(n // 2):
        circ.swap(q[i], q[n - i - 1])
    for i in reversed(range(n)):
        circ.h(q[i])
        for m in reversed(range(i)):
            circ.cp(-2 * math.pi / 2 ** (i - m + 1), q[i], q[m])
        circ.barrier()


def n_hadamard(circ, q, n):
    "apply n qubits hadamard in circ on q"
    for i in range(n):
        circ.h(q[i])


def build_state_vector(circ, inp, s):
    "build state vector in circ from inp a binary string"
    for i, e in enumerate(inp):
        if e == "1":
            circ.x(s[i])


nancilla = 3
theta = 0.78
q = QuantumRegister(nancilla, "q")
s = QuantumRegister(1, "s")
c = ClassicalRegister(nancilla, "c")

qpe = QuantumCircuit(q, s, c)

build_state_vector(qpe, "1", s)

# Applying hadammard on ancilla
n_hadamard(qpe, q, nancilla)

for i in range(nancilla):
    # Applying U^(2^(n-j)) on qubit j
    qpe.cp(2 * math.pi * theta * 2 ** (nancilla - i - 1), q[i], s[0])

# Applying inverse QFT
qft_dagger(qpe, q, nancilla)

for i in range(nancilla):
    qpe.measure(q[i], c[i])

backend = BasicSimulator()
results = backend.run(transpile(qpe, backend), shots=1000, seed_simulator=1234).result()
answer = results.get_counts()
print(answer)
