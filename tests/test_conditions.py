"""S16: conditions on classical bits nothing has written yet."""

from __future__ import annotations

from collections.abc import Callable

import pytest
from _helpers import record_and_analyze
from qiskit import QuantumCircuit, transpile
from qiskit.circuit.classical import expr

from qisdebug.core.model import Finding, Run
from qisdebug.qiskit import control_flow

aer = pytest.importorskip("qiskit_aer")


def _found(run: Run) -> list[Finding]:
    """Return ``run``'s S16 findings."""
    return [f for f in run.findings if f.rule == "S16"]


def _run(build: Callable[[], QuantumCircuit]) -> Run:
    """Record and analyse one run of the circuit ``build`` returns."""
    return record_and_analyze(lambda: aer.AerSimulator().run(build(), shots=10).result())


def _teleport() -> QuantumCircuit:
    """Return a teleportation with its corrections after the measurements."""
    qc = QuantumCircuit(3, 3)
    qc.h(1)
    qc.cx(1, 2)
    qc.cx(0, 1)
    qc.h(0)
    qc.measure([0, 1], [0, 1])
    with qc.if_test((qc.clbits[1], 1)):
        qc.x(2)
    with qc.if_test((qc.clbits[0], 1)):
        qc.z(2)
    qc.measure(2, 2)
    return qc


def _until_success() -> QuantumCircuit:
    """Return a repeat-until-success loop, whose own body writes the bit it tests."""
    qc = QuantumCircuit(1, 1)
    with qc.while_loop((qc.clbits[0], 0)):
        qc.h(0)
        qc.measure(0, 0)
    return qc


def _previous_round() -> QuantumCircuit:
    """Return a loop that corrects on the bit its previous turn measured."""
    qc = QuantumCircuit(2, 1)
    with qc.for_loop(range(3)):
        with qc.if_test((qc.clbits[0], 1)):
            qc.x(1)
        qc.h(0)
        qc.measure(0, 0)
    return qc


def _half_register() -> QuantumCircuit:
    """Return a condition on a register of which one bit is measured."""
    qc = QuantumCircuit(2, 2)
    qc.h(0)
    qc.measure(0, 0)
    with qc.if_test((qc.cregs[0], 1)):
        qc.x(1)
    return qc


def _nested() -> QuantumCircuit:
    """Return a condition inside another, on a bit measured before both."""
    qc = QuantumCircuit(2, 2)
    qc.measure([0, 1], [0, 1])
    with qc.if_test((qc.clbits[0], 1)):
        with qc.if_test((qc.clbits[1], 1)):
            qc.x(0)
    return qc


@pytest.mark.parametrize(
    "build", [_teleport, _until_success, _previous_round, _half_register, _nested]
)
def test_conditions_on_written_bits_are_quiet(build: Callable[[], QuantumCircuit]) -> None:
    """Ordinary feed-forward, loops and partly measured registers are not reported."""
    run = _run(build)
    assert not _found(run)
    assert run.coverage.checks["S16"].startswith("ok")


def test_a_condition_before_its_measurement_is_a_problem() -> None:
    """The finding is on the condition and points to the later measurement."""

    def build() -> QuantumCircuit:
        qc = QuantumCircuit(2, 2)
        with qc.if_test((qc.clbits[0], 1)):
            qc.x(1)
        qc.measure(0, 0)
        return qc

    (finding,) = _found(_run(build))
    assert finding.severity == "problem" and "never runs" in finding.message
    assert finding.at is not None and finding.related[0].line == finding.at.line + 2


def test_a_condition_on_a_bit_never_measured_is_a_warning() -> None:
    """With an all-zero value the condition always holds."""

    def build() -> QuantumCircuit:
        qc = QuantumCircuit(2, 2)
        qc.measure(0, 0)
        with qc.if_test((qc.clbits[1], 0)):
            qc.x(1)
        return qc

    (finding,) = _found(_run(build))
    assert finding.severity == "warning" and "holds in every shot" in finding.message


def test_a_circuit_only_transpiled_is_checked() -> None:
    """As S2-S5 do, S16 reads a circuit that was transpiled and never run."""

    def body() -> None:
        qc = QuantumCircuit(1, 1)
        with qc.if_test((qc.clbits[0], 1)):
            qc.x(0)
        qc.measure(0, 0)
        transpile(qc, aer.AerSimulator())

    assert [f.severity for f in _found(record_and_analyze(body))] == ["problem"]


def test_no_conditions_is_not_applicable() -> None:
    """A circuit without control flow gives S16 nothing to check."""

    def build() -> QuantumCircuit:
        qc = QuantumCircuit(1, 1)
        qc.measure(0, 0)
        return qc

    assert _run(build).coverage.checks["S16"].startswith("n/a")


def test_switches_expressions_and_stores_are_read() -> None:
    """A switch on a register and an expression are conditions; a store writes its bit."""
    qc = QuantumCircuit(1, 2)
    with qc.switch(qc.cregs[0]) as case:
        with case(1):
            qc.x(0)
    with qc.if_test(expr.logic_not(qc.clbits[1])):
        qc.x(0)
    walked = control_flow.walk(qc)
    assert walked.conditions == 2
    assert [(c.name, c.bits, c.holds) for c in walked.early] == [
        ("switch_case", [0, 1], None),
        ("if_else", [1], None),
    ]
    stored = QuantumCircuit(1, 1)
    stored.store(stored.clbits[0], True)
    with stored.if_test((stored.clbits[0], 1)):
        stored.x(0)
    assert control_flow.walk(stored).early == []


def test_a_condition_inside_a_block_is_placed_on_the_outer_instruction() -> None:
    """A nested condition maps its bits and position to the outermost circuit."""
    qc = QuantumCircuit(2, 3)
    qc.measure(0, 2)
    with qc.if_test((qc.clbits[2], 1)):
        with qc.if_test((qc.clbits[1], 1)):
            qc.x(0)
    (early,) = control_flow.walk(qc).early
    assert (early.position, early.bits, early.written_at) == (1, [1], None)
