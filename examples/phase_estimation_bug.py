"""A wrong-but-valid circuit: phase estimation with ``crz`` where ``cp`` belongs.

Run with::

    qisdebug run examples/phase_estimation_bug.py

No rule can tell that ``crz`` is the wrong gate here: the circuit is valid,
it just computes something else. The verdict says no problems were found by
the checks that ran. To localize the bug, say what the state should be after
a few lines and let qisdebug find the first line where it is not::

    qisdebug show --at phase_estimation_bug.py:39   # what that line built, and the state
    qisdebug check --expect examples/phase_estimation_expectations.json

``check`` reports the controlled-rotation line as the first failing point.
Changing ``crz`` to ``cp`` makes every point pass.
"""

import numpy as np
from qiskit import QuantumCircuit
from qiskit.providers.basic_provider import BasicSimulator

from _qpe import inverse_qft_and_measure, prepare_eigenstate_and_superposition, qpe_registers


def phase_estimation(theta: float) -> QuantumCircuit:
    """Return a 3-qubit QPE circuit for the eigenphase ``theta`` of a phase gate."""
    eval_reg, target_reg, cr = qpe_registers()
    qc = QuantumCircuit(eval_reg, target_reg, cr, name="qpe")
    prepare_eigenstate_and_superposition(qc, eval_reg, target_reg)
    for k in range(3):
        qc.crz(2**k * theta, eval_reg[k], target_reg[0])
    inverse_qft_and_measure(qc, eval_reg, cr)
    return qc


qpe = phase_estimation(theta=np.pi / 2)
counts = BasicSimulator().run(qpe, shots=4000, seed_simulator=7).result().get_counts()
print(f"counts: {counts}")
print(f"expected a single peak at 010, got {max(counts, key=counts.get)!r}")
