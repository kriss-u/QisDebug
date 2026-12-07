"""Measure two entangled flags into their own registers and count how often both are set."""

from qiskit import ClassicalRegister, QuantumCircuit, QuantumRegister
from qiskit.providers.basic_provider import BasicSimulator

alarm = ClassicalRegister(1, "alarm")
ack = ClassicalRegister(1, "ack")
qc = QuantumCircuit(QuantumRegister(2, "q"), alarm, ack)
qc.h(0)
qc.cx(0, 1)
qc.measure(0, alarm[0])
qc.measure(1, ack[0])
counts = BasicSimulator().run(qc, shots=200, seed_simulator=1234).result().get_counts()
both = counts.get("1 1", 0)
print(f"both set in {both} of 200 shots")
