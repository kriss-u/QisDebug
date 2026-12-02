"""Grover search for 11 on two qubits; the oracle uncomputes its ancilla before the diffuser."""

from qiskit import AncillaRegister, ClassicalRegister, QuantumCircuit, QuantumRegister
from qiskit.providers.basic_provider import BasicSimulator


def oracle(qc, search, anc):
    qc.ccx(search[0], search[1], anc[0])
    qc.z(anc[0])
    qc.ccx(search[0], search[1], anc[0])


def diffuser(qc, search):
    qc.h(search)
    qc.x(search)
    qc.cz(search[0], search[1])
    qc.x(search)
    qc.h(search)


search = QuantumRegister(2, "search")
anc = AncillaRegister(1, "anc")
result = ClassicalRegister(2, "result")
qc = QuantumCircuit(search, anc, result)
qc.h(search)
oracle(qc, search, anc)
diffuser(qc, search)
qc.measure(search, result)
counts = BasicSimulator().run(qc, shots=400, seed_simulator=1234).result().get_counts()
print("found 11 in", counts.get("11", 0), "of 400 shots")
