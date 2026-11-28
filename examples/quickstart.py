"""Plain Qiskit with no qisdebug lines: record it from the outside.

Run it under qisdebug in either of these ways::

    qisdebug run examples/quickstart.py
    QISDEBUG=1 python examples/quickstart.py

Then read what was recorded::

    qisdebug show                  # the verdict
    qisdebug show --at _circuits.py:11    # the state after the GHZ entangling gates
    qisdebug show --gui            # the window (pip install "qisdebug[gui]")

This script is correct, so the verdict lists the checks that ran and no
problems. Delete the qisdebug commands and nothing in the script changes.
"""

from qiskit import transpile
from qiskit.providers.basic_provider import BasicSimulator

from _circuits import ghz_circuit

backend = BasicSimulator()
qc = ghz_circuit()
transpiled = transpile(qc, backend, optimization_level=1)
counts = backend.run(transpiled, shots=1000, seed_simulator=7).result().get_counts()
print(counts)
