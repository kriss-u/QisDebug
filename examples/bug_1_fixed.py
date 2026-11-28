"""Corrected version of ``bug_1.py``: controlled-phase (``cp``) gates in order.

``qisdebug run examples/bug_1_fixed.py`` reports no problems: the same
``assert_state`` as in ``bug_1.py`` now holds.
"""

import numpy as np
from qiskit import QuantumCircuit
from qiskit.providers.basic_provider import BasicSimulator
import qisdebug
from _qpe import inverse_qft_and_measure, prepare_eigenstate_and_superposition, qpe_registers

eval_reg, target_reg, cr = qpe_registers()
qc = QuantumCircuit(eval_reg, target_reg, cr)
prepare_eigenstate_and_superposition(qc, eval_reg, target_reg)

theta = np.pi / 2

qc.cp(1 * theta, eval_reg[0], target_reg[0])
qc.cp(2 * theta, eval_reg[1], target_reg[0])
qc.cp(4 * theta, eval_reg[2], target_reg[0])

expected = np.zeros(16, dtype=complex)
for k in range(8):
    expected[8 + k] = np.exp(1j * theta * k) / np.sqrt(8)
qisdebug.assert_state(qc, expected, label="phase kickback")

inverse_qft_and_measure(qc, eval_reg, cr)

counts = BasicSimulator().run(qc, shots=4000, seed_simulator=7).result().get_counts()
print(counts)
