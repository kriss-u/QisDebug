"""C4 and S15 and the ``objects`` hooks: comparisons of quantum objects and renamed gates."""

from __future__ import annotations

import numpy as np
from _helpers import record, record_and_analyze
from qiskit import QuantumCircuit
from qiskit.circuit import Gate
from qiskit.circuit.library import RZGate, XGate
from qiskit.quantum_info import Operator, SparsePauliOp, Statevector

from qisdebug.core.model import Finding, Run


def _rx_pi() -> QuantumCircuit:
    """Return RX(pi) on one qubit: -i|1⟩, |1⟩ up to a global phase."""
    qc = QuantumCircuit(1)
    qc.rx(np.pi, 0)
    return qc


def _rule(run: Run, rule: str) -> list[Finding]:
    """Return ``run``'s findings of ``rule``."""
    return [f for f in run.findings if f.rule == rule]


def test_equality_hooks_record_equivalent_objects_found_different() -> None:
    """``==`` and ``!=`` on states, operators and Pauli sums equal up to phase or order."""

    def body() -> None:
        _ = Statevector(_rx_pi()) == Statevector.from_label("1")
        _ = Operator(_rx_pi()) != Operator.from_label("X")
        _ = SparsePauliOp(["XI", "IX"]) == SparsePauliOp(["IX", "XI"])

    run = record(body)
    assert run.coverage.hooks["objects"] is True
    assert [(c.kind, c.reason) for c in run.comparisons] == [
        ("Statevector", "global_phase"),
        ("Operator", "global_phase"),
        ("SparsePauliOp", "terms"),
    ]
    assert np.isclose(run.comparisons[0].phase or 0.0, -np.pi / 2)


def test_equality_hooks_skip_objects_that_really_differ_or_are_equal() -> None:
    """A different state, an equal one, and a different size are not recorded."""

    def body() -> None:
        _ = Statevector(_rx_pi()) == Statevector.from_label("0")
        _ = Statevector.from_label("1") == Statevector.from_label("1")
        _ = Statevector.from_label("1") == Statevector.from_label("01")

    assert record(body).comparisons == []


def test_rename_hook_records_only_standard_gates() -> None:
    """A mutable X renamed is recorded; a gate of the user's own renamed is not."""

    def body() -> None:
        flip = XGate().to_mutable()
        flip.name = "slow_x"
        mine = Gate("mine", 1, [])
        mine.name = "still_mine"
        RZGate(0.3).name = "virtual_rz"

    run = record(body)
    assert [(n.standard, n.name) for n in run.renames] == [("x", "slow_x"), ("rz", "virtual_rz")]


def test_c4_is_a_warning_naming_the_phase() -> None:
    """The finding says the two are equal up to a global phase of -π/2."""

    def body() -> None:
        if Statevector(_rx_pi()) != Statevector.from_label("1"):
            pass

    (finding,) = _rule(record_and_analyze(body), "C4")
    assert finding.severity == "warning"
    assert "global phase" in finding.message and "-0.5π" in finding.message
    assert "equiv" in finding.next_step


def test_s15_is_a_warning_at_the_rename() -> None:
    """The finding is on the line that set the name."""

    def body() -> None:
        flip = XGate().to_mutable()
        flip.name = "slow_x"

    (finding,) = _rule(record_and_analyze(body), "S15")
    assert finding.severity == "warning"
    assert "`slow_x`" in finding.message and "`x`" in finding.message


def test_no_comparisons_or_renames_is_not_applicable() -> None:
    """With nothing recorded, C4 and S15 say they had nothing to check."""

    def body() -> None:
        QuantumCircuit(1).x(0)

    run = record_and_analyze(body)
    assert run.coverage.checks["C4"].startswith("n/a")
    assert run.coverage.checks["S15"].startswith("n/a")
