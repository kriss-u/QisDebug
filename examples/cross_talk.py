"""A QFT adder of two 2-qubit registers, ``a`` and ``b``, into ``a``.

Run with::

    qisdebug run examples/cross_talk.py
    qisdebug show --gui

The controlled-phase gates between the two registers are where a wrong
angle or a swapped control would go unnoticed. ``show --at cross_talk.py:30``
prints the state after the first cross-register gate, with qubit 0 on the
right of every basis label.
"""

import numpy as np
from qiskit import ClassicalRegister, QuantumCircuit, QuantumRegister
from qiskit.providers.basic_provider import BasicSimulator

reg_a = QuantumRegister(2, name="a")
reg_b = QuantumRegister(2, name="b")
total = ClassicalRegister(2, name="sum")
qc = QuantumCircuit(reg_a, reg_b, total)

qc.x(reg_a[1])
qc.x(reg_b[0])
qc.h(reg_a[1])
qc.cp(np.pi / 2, reg_a[1], reg_a[0])
qc.h(reg_a[0])
qc.swap(reg_a[0], reg_a[1])

qc.cp(np.pi / 2, reg_b[0], reg_a[0])
qc.cp(np.pi, reg_b[1], reg_a[0])
qc.cp(np.pi, reg_b[0], reg_a[1])
qc.cp(2 * np.pi, reg_b[1], reg_a[1])

qc.swap(reg_a[0], reg_a[1])
qc.h(reg_a[0])
qc.cp(-np.pi / 2, reg_a[1], reg_a[0])
qc.h(reg_a[1])
qc.measure(reg_a, total)

print(BasicSimulator().run(qc, shots=2000, seed_simulator=7).result().get_counts())
