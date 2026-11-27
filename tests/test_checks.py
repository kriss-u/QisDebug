"""Rule behaviour on small circuits, beyond what the corpus covers."""

from __future__ import annotations

import numpy as np
from _helpers import record_and_analyze, rules
from qiskit import QuantumCircuit, transpile
from qiskit.circuit import Parameter
from qiskit.providers.basic_provider import BasicSimulator

SIM = BasicSimulator()


def _run(qc: QuantumCircuit) -> None:
    SIM.run(qc, shots=200, seed_simulator=3).result().get_counts()


def test_clean_bell_circuit_has_no_findings() -> None:
    """A correct circuit produces no findings, and every check reports ok."""

    def body() -> None:
        qc = QuantumCircuit(2, 2)
        qc.h(0)
        qc.cx(0, 1)
        qc.measure([0, 1], [0, 1])
        _run(qc)

    run = record_and_analyze(body)
    assert run.findings == []
    assert all(status.startswith("ok") for status in run.coverage.checks.values()), (
        run.coverage.checks
    )


def test_retranspiling_after_extending_is_not_stale() -> None:
    """R8 stays quiet when a circuit is extended and transpiled again before the second run."""

    def body() -> None:
        qc = QuantumCircuit(2, 2)
        qc.h(0)
        qc.measure([0, 1], [0, 1])
        _run(transpile(qc, SIM, seed_transpiler=1))
        qc2 = QuantumCircuit(2, 2)
        qc2.h(0)
        qc2.cx(0, 1)
        qc2.measure([0, 1], [0, 1])
        _run(transpile(qc2, SIM, seed_transpiler=1))

    assert "R8" not in [rule for rule, _ in rules(record_and_analyze(body))]


def test_unused_copy_is_r1_but_used_copy_is_not() -> None:
    """R1 fires for a discarded copy and not for one that runs."""

    def body() -> None:
        qc = QuantumCircuit(1, 1)
        qc.x(0)
        qc.measure(0, 0)
        qc.copy()
        used = qc.copy()
        _run(used)

    assert rules(record_and_analyze(body)).count(("R1", "problem")) == 1


def test_single_parameter_binding_is_not_r6() -> None:
    """R6 needs two or more parameters; a single positional value is unambiguous."""
    theta = Parameter("theta")

    def body() -> None:
        qc = QuantumCircuit(1, 1)
        qc.ry(theta, 0)
        qc.measure(0, 0)
        _run(qc.assign_parameters([np.pi]))

    assert "R6" not in [rule for rule, _ in rules(record_and_analyze(body))]


def test_ancilla_measured_alone_is_not_r5() -> None:
    """R5 stays quiet unless the qubits measured with an untouched one share one setting line."""

    def body() -> None:
        qc = QuantumCircuit(2, 2)
        qc.x(0)
        qc.measure([0, 1], [0, 1])
        _run(qc)

    assert "R5" not in [rule for rule, _ in rules(record_and_analyze(body))]


def test_correct_bit_order_read_is_not_c1() -> None:
    """C1 stays quiet for a key that has probability."""

    def body() -> None:
        qc = QuantumCircuit(2, 2)
        qc.x(0)
        qc.measure([0, 1], [0, 1])
        assert SIM.run(qc, shots=10, seed_simulator=1).result().get_counts()["01"] == 10

    assert "C1" not in [rule for rule, _ in rules(record_and_analyze(body))]
