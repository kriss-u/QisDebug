"""Buggy 3-qubit phase estimation, the README's walkthrough of an assertion.

The controlled rotations use ``crz`` where the algorithm needs a controlled
phase (``cp``), and apply the powers of the phase in the wrong order. The
circuit is valid, so no rule can flag it; the ``assert_state`` line says what
the state should be after the rotations, and qisdebug reports where it is
not::

    qisdebug run examples/bug_1.py

prints an E1 problem at the assertion's line, with the fidelity between the
expected and the actual state. Without a recording session the assertion
costs one check and does nothing, so it can stay in the code.
``bug_1_fixed.py`` is the corrected version; its assertion passes.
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

qc.crz(4 * theta, eval_reg[0], target_reg[0])
qc.crz(2 * theta, eval_reg[1], target_reg[0])
qc.crz(1 * theta, eval_reg[2], target_reg[0])

expected = np.zeros(16, dtype=complex)
for k in range(8):
    expected[8 + k] = np.exp(1j * theta * k) / np.sqrt(8)
qisdebug.assert_state(qc, expected, label="phase kickback")

inverse_qft_and_measure(qc, eval_reg, cr)

counts = BasicSimulator().run(qc, shots=4000, seed_simulator=7).result().get_counts()
print(counts)
