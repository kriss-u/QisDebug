"""Flip a qubit with an RX rotation, check it reached |1⟩, and correct it if not."""

import numpy as np
from qiskit import QuantumCircuit
from qiskit.primitives import StatevectorSampler
from qiskit.quantum_info import Statevector

qc = QuantumCircuit(1)
qc.rx(np.pi, 0)
target = Statevector.from_label("1")
if not Statevector(qc).equiv(target):
    qc.x(0)
qc.measure_all()
print(StatevectorSampler(seed=1234).run([qc], shots=100).result()[0].data.meas.get_counts())
