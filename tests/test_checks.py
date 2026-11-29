"""Rule behaviour on small circuits, beyond what the corpus covers."""

from __future__ import annotations

import numpy as np
import pytest
from _helpers import record_and_analyze, rules
from qiskit import QuantumCircuit, transpile
from qiskit.circuit import Parameter
from qiskit.providers.basic_provider import BasicSimulator

SIM = BasicSimulator()


def _run(qc: QuantumCircuit) -> None:
    SIM.run(qc, shots=200, seed_simulator=3).result().get_counts()


def test_clean_bell_circuit_has_no_findings() -> None:
    """A correct circuit produces no findings; checks with something to examine report ok.

    The others say n/a, never ok: this run derived no circuits, transpiled
    nothing and read no counts, so S1, S6, S7, P1, P2 and C1 had nothing to do.
    """

    def body() -> None:
        qc = QuantumCircuit(2, 2)
        qc.h(0)
        qc.cx(0, 1)
        qc.measure([0, 1], [0, 1])
        _run(qc)

    run = record_and_analyze(body)
    assert run.findings == []
    checks = run.coverage.checks
    assert {rule for rule, s in checks.items() if s.startswith("ok")} >= {"S2", "S3", "S4", "S5"}
    assert checks["P3"] == "ok: 1 run with counts checked"
    assert checks["S1"] == "n/a: no derived circuits in this run"
    assert all(s.startswith(("ok", "n/a")) for s in checks.values()), checks


def test_retranspiling_after_extending_is_not_stale() -> None:
    """P1 stays quiet when a circuit is extended and transpiled again before the second run."""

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

    assert "P1" not in [rule for rule, _ in rules(record_and_analyze(body))]


def test_unused_copy_is_r1_but_used_copy_is_not() -> None:
    """S1 fires for a discarded copy and not for one that runs."""

    def body() -> None:
        qc = QuantumCircuit(1, 1)
        qc.x(0)
        qc.measure(0, 0)
        qc.copy()
        used = qc.copy()
        _run(used)

    assert rules(record_and_analyze(body)).count(("S1", "problem")) == 1


def test_single_parameter_binding_is_not_r6() -> None:
    """S6 needs two or more parameters; a single positional value is unambiguous."""
    theta = Parameter("theta")

    def body() -> None:
        qc = QuantumCircuit(1, 1)
        qc.ry(theta, 0)
        qc.measure(0, 0)
        _run(qc.assign_parameters([np.pi]))

    assert "S6" not in [rule for rule, _ in rules(record_and_analyze(body))]


def test_ancilla_measured_alone_is_not_r5() -> None:
    """S5 stays quiet unless the qubits measured with an untouched one share one setting line."""

    def body() -> None:
        qc = QuantumCircuit(2, 2)
        qc.x(0)
        qc.measure([0, 1], [0, 1])
        _run(qc)

    assert "S5" not in [rule for rule, _ in rules(record_and_analyze(body))]


def test_correct_bit_order_read_is_not_c1() -> None:
    """C1 stays quiet for a key that has probability."""

    def body() -> None:
        qc = QuantumCircuit(2, 2)
        qc.x(0)
        qc.measure([0, 1], [0, 1])
        assert SIM.run(qc, shots=10, seed_simulator=1).result().get_counts()["01"] == 10

    assert "C1" not in [rule for rule, _ in rules(record_and_analyze(body))]


@pytest.mark.parametrize("simulator", ["basic", "aer"])
def test_device_transpiled_circuit_on_a_simulator_is_not_a_mismatch(simulator: str) -> None:
    """P2 stays quiet when a circuit transpiled for a device runs on an ideal simulator."""
    if simulator == "aer":
        pytest.importorskip("qiskit_aer")
    from qiskit.providers.fake_provider import GenericBackendV2

    def body() -> None:
        qc = QuantumCircuit(3, 3)
        qc.h(0)
        qc.cx(0, 2)
        qc.measure(range(3), range(3))
        device = GenericBackendV2(3, coupling_map=[[0, 1], [1, 0], [1, 2], [2, 1]], seed=1)
        isa = transpile(qc, device, seed_transpiler=1)
        if simulator == "aer":
            from qiskit_aer import AerSimulator

            backend = AerSimulator()
        else:
            backend = BasicSimulator()
        backend.run(isa, shots=100, seed_simulator=1).result()

    run = record_and_analyze(body)
    assert "P2" not in [rule for rule, _ in rules(run)]
    assert run.coverage.checks["P2"].startswith("ok")
