"""C2: a statevector read from a circuit that measures is one collapsed outcome."""

from __future__ import annotations

from typing import Any

import pytest
from _helpers import record_and_analyze
from qiskit import QuantumCircuit

from qisdebug.core.model import Finding, Run

aer = pytest.importorskip("qiskit_aer")


def _c2(run: Run) -> list[Finding]:
    return [f for f in run.findings if f.rule == "C2"]


def _backend() -> Any:
    return aer.AerSimulator(method="statevector", shots=1)


def _bell(measured: bool) -> QuantumCircuit:
    qc = QuantumCircuit(2, 2)
    qc.h(0)
    qc.cx(0, 1)
    if measured:
        qc.measure([0, 1], [0, 1])
    return qc


def test_a_bell_state_measured_then_read_is_reported_at_the_read() -> None:
    """The read names the measured qubits and sits on the ``get_statevector`` line."""

    def body() -> None:
        qc = _bell(measured=True)
        qc.append(aer.library.SaveStatevector(qc.num_qubits), qc.qubits)
        result = _backend().run(qc, seed_simulator=1).result()
        result.get_statevector()

    run = record_and_analyze(body)
    [finding] = _c2(run)
    assert finding.severity == "warning" and finding.at is not None
    assert "measures qubit(s) 0, 1, which were in superposition" in finding.message
    assert finding.at.function.endswith("body")
    assert run.coverage.checks["C2"] == "warning"


def test_a_certain_outcome_is_not_reported() -> None:
    """``x`` then a measurement: collapse leaves the state as it was."""

    def body() -> None:
        qc = QuantumCircuit(1, 1)
        qc.x(0)
        qc.measure(0, 0)
        qc.append(aer.library.SaveStatevector(qc.num_qubits), qc.qubits)
        _backend().run(qc).result().get_statevector()

    run = record_and_analyze(body)
    assert _c2(run) == []
    assert run.coverage.checks["C2"] == "ok: 1 statevector read checked"


def test_a_lesson_about_collapse_is_not_reported() -> None:
    """The program read the same circuit's state before adding the measurements."""

    def body() -> None:
        backend = _backend()
        for measured in (False, True):
            qc = _bell(measured=measured)
            qc.append(aer.library.SaveStatevector(qc.num_qubits), qc.qubits)
            backend.run(qc, seed_simulator=1).result().get_statevector()

    assert _c2(record_and_analyze(body)) == []


def test_the_state_saved_before_or_after_the_measurements() -> None:
    """``save_statevector()`` ahead of ``measure`` reads the superposition; after it, a collapse."""

    def run_saved(before: bool) -> Run:
        def body() -> None:
            qc = _bell(measured=False)
            save = aer.library.SaveStatevector(qc.num_qubits)
            if before:
                qc.append(save, qc.qubits)
            qc.measure([0, 1], [0, 1])
            if not before:
                qc.append(save, qc.qubits)
            aer.AerSimulator().run(qc, seed_simulator=1).result().get_statevector()

        return record_and_analyze(body)

    assert _c2(run_saved(before=True)) == []
    assert len(_c2(run_saved(before=False))) == 1


def test_a_run_that_reads_no_statevector_says_so() -> None:
    """Counts alone: C2 has nothing to examine."""

    def body() -> None:
        qc = _bell(measured=True)
        qc.append(aer.library.SaveStatevector(qc.num_qubits), qc.qubits)
        _backend().run(qc, seed_simulator=1).result().get_counts()

    run = record_and_analyze(body)
    assert run.coverage.checks["C2"].startswith("n/a")
