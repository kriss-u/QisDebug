"""Save a circuit that undoes a state preparation, load it back and run it."""

import io

import numpy as np
from qiskit import QuantumCircuit, qpy
from qiskit.circuit.library import StatePreparation
from qiskit.primitives import StatevectorSampler

amplitudes = np.sqrt([0.1, 0.2, 0.3, 0.4])
qc = QuantumCircuit(2)
qc.append(StatePreparation(amplitudes).inverse(), [0, 1])

stream = io.BytesIO()
qpy.dump(qc.decompose("state_preparation_dg"), stream)
stream.seek(0)
undo = qpy.load(stream)[0]

check = QuantumCircuit(2)
check.append(StatePreparation(amplitudes), [0, 1])
check.compose(undo, inplace=True)
check.measure_all()
counts = StatevectorSampler(seed=1234).run([check], shots=100).result()[0].data.meas.get_counts()
print("counts:", dict(sorted(counts.items())))
