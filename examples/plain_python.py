"""A buggy Grover search that opens qisdebug's view by itself: run it with plain python.

    python examples/plain_python.py

No ``qisdebug run`` and no environment variable: the ``qisdebug.start``
line below records the script, and when the script ends the run opens in
the view it names. Change ``view`` to ``"gui"`` for the window, or remove it
to only record (then ``qisdebug show`` prints the findings).

The search is for ``|q1 q0> = |01>`` and should find it every time. It has
two bugs, and the view shows them one at a time:

1. R1 (problem): the diffuser is composed without ``inplace=True``, so the
   circuit that runs never gets it, and every outcome is equally likely.
2. Fix it (``grover.compose(diffuser(), inplace=True)``), press ``r`` in the
   view to run the script again, and C1 (problem) appears: the marked item
   is looked up with its bits reversed (``"10"`` instead of ``"01"``).
"""

from qiskit import QuantumCircuit
from qiskit.providers.basic_provider import BasicSimulator

import qisdebug

qisdebug.start(view="tui")


def oracle() -> QuantumCircuit:
    """Flip the phase of |q1 q0> = |01>."""
    qc = QuantumCircuit(2, name="oracle")
    qc.x(1)
    qc.cz(0, 1)
    qc.x(1)
    return qc


def diffuser() -> QuantumCircuit:
    """Reflect about the uniform superposition."""
    qc = QuantumCircuit(2, name="diffuser")
    qc.h([0, 1])
    qc.x([0, 1])
    qc.cz(0, 1)
    qc.x([0, 1])
    qc.h([0, 1])
    return qc


grover = QuantumCircuit(2, 2)
grover.h([0, 1])
grover.compose(oracle(), inplace=True)
grover.compose(diffuser())
grover.measure([0, 1], [0, 1])

counts = BasicSimulator().run(grover, shots=1000, seed_simulator=7).result().get_counts()
marked = "10"
print(f"p(marked) = {counts.get(marked, 0) / 1000:.2f}  (should be 1.00)")
