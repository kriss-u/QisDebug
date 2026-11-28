"""assert_state / assert_distribution / assert_equivalent: free when idle, E1 when they fail."""

from __future__ import annotations

import math
from pathlib import Path

import pytest
from _helpers import clean_environment, record, record_and_analyze, run_python
from qiskit import QuantumCircuit
from qiskit.quantum_info import Statevector

import qisdebug
from qisdebug.core import session

HALF = 1 / math.sqrt(2)


def _bell() -> QuantumCircuit:
    qc = QuantumCircuit(2)
    qc.h(0)
    qc.cx(0, 1)
    return qc


def test_inactive_assertions_record_nothing_and_import_nothing() -> None:
    """Without a session, an assertion returns at once: no session, no Qiskit import."""
    code = (
        "import sys, qisdebug\n"
        "qisdebug.assert_state(object(), [1, 0])\n"
        "qisdebug.assert_distribution(object(), {'0': 1.0})\n"
        "qisdebug.assert_equivalent(object(), object())\n"
        "print(qisdebug.recording(), 'qiskit' in sys.modules)\n"
    )
    result = run_python(code, clean_environment())
    assert result.returncode == 0, result.stderr
    assert result.stdout.split() == ["False", "False"]


def test_assertion_is_recorded_with_its_line_and_snapshot() -> None:
    """The assertion keeps the program, its length at that moment and the call's line."""

    def body() -> None:
        qc = _bell()
        qisdebug.assert_state(qc, {"00": HALF, "11": HALF}, label="bell")
        qc.x(0)

    run = record(body)
    (assertion,) = run.assertions
    assert assertion.kind == "state" and assertion.label == "bell"
    assert assertion.upto_op == 2
    assert assertion.at is not None and assertion.at.file.endswith("test_assertions.py")
    assert assertion.circuit_b64
    assert assertion.expected == {"00": [HALF, 0.0], "11": [HALF, 0.0]}


def test_passing_assertions_produce_no_finding() -> None:
    """State (from a Statevector), distribution and equivalence that hold are quiet."""

    def body() -> None:
        qc = _bell()
        qisdebug.assert_state(qc, Statevector.from_label("00").evolve(_bell()))
        qisdebug.assert_distribution(qc, {"00": 0.5, "11": 0.5})
        qisdebug.assert_equivalent(qc, _bell())

    run = record_and_analyze(body)
    assert [f.rule for f in run.findings if f.rule == "E1"] == []
    assert run.coverage.checks["E1"] == "ok: 3 assertions checked"
    assert len(run.assertions) == 3
    lines = [at.line for at in run.coverage.examined["E1"]]
    assert lines == [a.at.line for a in run.assertions if a.at is not None] and len(lines) == 3


def test_no_assertions_is_not_a_pass() -> None:
    """Without any assert_* call, E1 says there was nothing to check instead of ok."""
    run = record_and_analyze(_bell)
    assert run.coverage.checks["E1"] == "n/a: no assertions in this run"
    assert "E1" not in run.coverage.examined


def test_failing_assertion_is_an_e1_problem_at_its_line() -> None:
    """A wrong expectation becomes an E1 problem pointing at the assertion's line."""

    def body() -> None:
        qc = QuantumCircuit(2)
        qc.h(0)
        qc.cx(1, 0)
        qisdebug.assert_state(qc, {"00": HALF, "11": HALF}, label="bell")

    run = record_and_analyze(body)
    (finding,) = [f for f in run.findings if f.rule == "E1"]
    assert finding.severity == "problem" and finding.group == "expectations"
    assert "bell" in finding.message and "fidelity" in finding.message
    assert finding.at is not None and finding.at.function.endswith("body")
    assert finding.evidence["fidelity"] == pytest.approx(0.25)


def test_failing_distribution_and_equivalence() -> None:
    """Distribution by total variation; equivalence by unitary up to global phase."""

    def body() -> None:
        qc = _bell()
        qisdebug.assert_distribution(qc, {"00": 1.0})
        other = QuantumCircuit(2)
        other.h(1)
        qisdebug.assert_equivalent(qc, other)

    run = record_and_analyze(body)
    messages = sorted(f.message for f in run.findings if f.rule == "E1")
    assert len(messages) == 2
    assert "total variation distance 0.5000" in messages[0]
    assert "unitaries differ" in messages[1]


def test_snapshot_sees_the_circuit_as_it_was() -> None:
    """Gates added after the assertion do not affect it."""

    def body() -> None:
        qc = QuantumCircuit(1)
        qc.x(0)
        qisdebug.assert_state(qc, [0, 1])
        qc.x(0)

    run = record_and_analyze(body)
    assert not [f for f in run.findings if f.rule == "E1"]


def test_malformed_expectation_is_a_coverage_gap_not_an_exception() -> None:
    """Bad input never raises into the user's program; it is reported as a recording error."""

    def body() -> None:
        qisdebug.assert_state(_bell(), [1, 0, 0])
        qisdebug.assert_state("not a circuit", [1, 0])

    run = record(body)
    assert run.assertions == []
    hooks = [error.hook for error in run.coverage.hook_errors]
    assert hooks == ["assert_state", "assert_state"]


def test_raise_on_assert_raises_from_end(run_dir: Path) -> None:
    """With raise_on_assert, end() analyses here and raises for a failed assertion."""
    qisdebug.start(config=qisdebug.Config(raise_on_assert=True, run_dir=run_dir))
    qc = QuantumCircuit(1)
    qisdebug.assert_state(qc, [0, 1], label="excited")
    with pytest.raises(qisdebug.AssertionFailedError, match="excited"):
        qisdebug.end()
    assert not session.recording()
    (path,) = run_dir.glob("*.qdrun")
    assert qisdebug.load_run(path).manifest.analysis.state == "done"


def test_raise_on_assert_is_quiet_when_assertions_hold(run_dir: Path) -> None:
    """A passing assertion under raise_on_assert ends normally and returns the path."""
    qisdebug.start(config=qisdebug.Config(raise_on_assert=True, run_dir=run_dir))
    qisdebug.assert_state(QuantumCircuit(1), [1, 0])
    path = qisdebug.end()
    assert path is not None and path.exists()
