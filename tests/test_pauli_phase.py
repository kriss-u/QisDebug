"""S13 and the ``operators`` hooks: a Pauli whose phase is not the one the code gave it."""

from __future__ import annotations

import numpy as np
from _helpers import record, record_and_analyze
from qiskit.quantum_info import Pauli, PauliList

from qisdebug.core.model import Finding, Run

Z = np.array([True, True])
X = np.array([False, False])


def _s13(run: Run) -> list[Finding]:
    """Return ``run``'s S13 findings."""
    return [f for f in run.findings if f.rule == "S13"]


def test_hooks_record_a_phase_that_is_not_one_integer() -> None:
    """Arrays and floats are recorded with their values; integers are not recorded."""

    def body() -> None:
        Pauli((Z, X, np.array([0, 2])))
        Pauli((Z, X, 1.5))
        Pauli((Z, X, 2))
        Pauli((Z, X, np.int64(2)))
        Pauli("-ZZ")

    run = record(body)
    assert run.coverage.hooks["operators"] is True
    assert [(n.kind, n.label, n.given, n.size) for n in run.paulis] == [
        ("phase", "ZZ", [0.0, 2.0], 2),
        ("phase", "-iZZ", [1.5], 1),
    ]


def test_hooks_record_a_selection_only_from_a_pauli_with_a_phase() -> None:
    """``pauli[...]`` from user code on a signed Pauli is recorded with its source."""

    def body() -> None:
        signed = Pauli("-IZZ")
        _ = signed[0:2]
        _ = signed[[0, 1]]
        _ = Pauli("IZZ")[0:2]

    run = record(body)
    assert [(n.kind, n.source, n.label) for n in run.paulis] == [
        ("selection", "-IZZ", "ZZ"),
        ("selection", "-IZZ", "ZZ"),
    ]


def test_selection_inside_qiskit_is_not_recorded() -> None:
    """Qiskit selecting a Pauli's qubits for its own use is not the user's selection."""

    def body() -> None:
        PauliList([Pauli("-XZ"), Pauli("iYY")]).delete([0])
        Pauli("-XZ").delete([0])

    assert record(body).paulis == []


def test_an_array_of_phases_is_a_problem() -> None:
    """Only the first phase is read, so -ZZ becomes ZZ."""

    def body() -> None:
        Pauli((Z, X, np.array([0, 2])))

    (finding,) = _s13(record_and_analyze(body))
    assert finding.severity == "problem"
    assert "2 phases, [0, 2]" in finding.message and "`ZZ`" in finding.message


def test_a_phase_with_a_fraction_is_a_problem_and_a_whole_float_is_not() -> None:
    """0.3 / 0.1 prints as phase 2; 2.0 is the phase it says."""

    def body() -> None:
        Pauli((Z, X, 0.3 / 0.1))
        Pauli((Z, X, 2.0))

    run = record_and_analyze(body)
    (finding,) = _s13(run)
    assert finding.severity == "problem"
    assert "2.9999999999999996" in finding.message and "`-ZZ`" in finding.message
    assert run.coverage.checks["S13"] == "problem"


def test_selecting_qubits_of_a_signed_pauli_is_a_warning_once_per_line() -> None:
    """A selection in a loop is reported once, naming the phase it dropped."""

    def body() -> None:
        signed = Pauli("-iXYZ")
        for start in range(2):
            _ = signed[start : start + 2]

    (finding,) = _s13(record_and_analyze(body))
    assert finding.severity == "warning"
    assert "`-iXYZ`" in finding.message and "(`-i`)" in finding.message
    assert "delete" in finding.next_step


def test_no_pauli_with_a_phase_to_lose_is_not_applicable() -> None:
    """With nothing recorded, S13 says it had nothing to check rather than passing."""

    def body() -> None:
        _ = Pauli("ZZ")[0]

    run = record_and_analyze(body)
    assert _s13(run) == []
    assert run.coverage.checks["S13"].startswith("n/a")
