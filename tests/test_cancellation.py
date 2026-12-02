"""S10: adjacent gates that multiply to the identity, and the stretches the shadow finds."""

from __future__ import annotations

from _helpers import record_and_analyze
from qiskit import QuantumCircuit
from qiskit.circuit import Parameter
from qiskit.circuit.library import QFTGate
from qiskit.providers.basic_provider import BasicSimulator
from qiskit.providers.fake_provider import GenericBackendV2

from qisdebug.core.model import Finding, Run
from qisdebug.qiskit import convert, shadow


def _stretches(qc: QuantumCircuit) -> list[list[int]]:
    data = convert.qpy_b64(qc)
    assert data is not None
    found = shadow.cancelling_stretches(data)
    assert isinstance(found, list)
    return found


def _s10(run: Run) -> list[Finding]:
    return [f for f in run.findings if f.rule == "S10"]


def _run(qc: QuantumCircuit) -> None:
    BasicSimulator().run(qc, shots=20, seed_simulator=1).result().get_counts()


def test_pairs_and_powers_that_are_the_identity_are_found() -> None:
    """h², s⁴, t⁸, rz(a)·rz(-a), a gate and its inverse, symmetric gates in either qubit order."""
    qc = QuantumCircuit(3)
    qc.h(0)
    qc.x(1)
    qc.h(0)
    for _ in range(4):
        qc.s(2)
    for _ in range(8):
        qc.t(1)
    qc.rz(0.3, 2)
    qc.rz(-0.3, 2)
    qc.cz(0, 1)
    qc.cz(1, 0)
    qc.ccx(0, 1, 2)
    qc.ccx(1, 0, 2)
    qc.append(QFTGate(3), [0, 1, 2])
    qc.append(QFTGate(3).inverse(), [0, 1, 2])
    assert _stretches(qc) == [
        [0, 2],
        [3, 4, 5, 6],
        [7, 8, 9, 10, 11, 12, 13, 14],
        [15, 16],
        [17, 18],
        [19, 20],
        [21, 22],
    ]


def test_gates_that_do_not_cancel_exactly_are_not_found() -> None:
    """``cx`` with swapped roles, ``s`` twice (a ``z``) and three ``h`` reduce to something else."""
    qc = QuantumCircuit(2)
    qc.cx(0, 1)
    qc.cx(1, 0)
    qc.s(0)
    qc.s(0)
    qc.h(1)
    qc.h(1)
    qc.h(1)
    assert _stretches(qc) == [[4, 5]]


def test_anything_but_a_bound_gate_ends_a_stretch() -> None:
    """A barrier, a measurement, an unbound parameter or an identity gate sits between the pair."""
    theta = Parameter("theta")
    qc = QuantumCircuit(5, 1)
    betweens = (
        qc.barrier,
        qc.id,
        lambda q: qc.rz(theta, q),
        lambda q: qc.rz(0, q),
        lambda q: qc.measure(q, 0),
    )
    for qubit, between in enumerate(betweens):
        qc.x(qubit)
        between(qubit)
        qc.x(qubit)
    assert _stretches(qc) == []


def test_gates_from_a_helper_and_its_caller_are_reported() -> None:
    """The ``h`` a helper adds and the one its caller adds next name both lines."""

    def plus(qc: QuantumCircuit) -> None:
        qc.h(0)

    def body() -> None:
        qc = QuantumCircuit(1, 1)
        plus(qc)
        qc.h(0)
        qc.measure(0, 0)
        _run(qc)

    run = record_and_analyze(body)
    [finding] = _s10(run)
    assert finding.severity == "warning" and finding.at is not None
    assert finding.at.function.endswith("plus") and len(finding.related) == 1
    assert "cancel out" in finding.message and "on qubit 0" in finding.message
    assert run.coverage.checks["S10"] == "warning"


def test_one_line_repeated_by_a_loop_is_reported() -> None:
    """A loop that runs ``qc.x(1)`` twice cancels it; one line made both gates."""

    def body() -> None:
        qc = QuantumCircuit(2, 2)
        for _ in range(2):
            qc.x(1)
        qc.measure([0, 1], [0, 1])
        _run(qc)

    [finding] = _s10(record_and_analyze(body))
    assert "both at line" in finding.message


def test_a_block_repeated_by_a_loop_is_not_reported_at_its_seam() -> None:
    """An oracle between ``x`` gates, run twice, puts ``x`` next to ``x`` where the repeats meet."""

    def oracle(qc: QuantumCircuit) -> None:
        qc.x(0)
        qc.cz(0, 1)
        qc.x(0)

    def body() -> None:
        qc = QuantumCircuit(2, 2)
        qc.h([0, 1])
        for _ in range(2):
            oracle(qc)
        qc.measure([0, 1], [0, 1])
        _run(qc)

    run = record_and_analyze(body)
    assert _s10(run) == []
    assert run.coverage.checks["S10"] == "ok: 1 circuit run on an ideal simulator checked"


def test_a_circuit_run_only_on_a_noisy_backend_is_not_examined() -> None:
    """On a noisy backend the pair still adds noise, which may be the point."""

    def body() -> None:
        qc = QuantumCircuit(2, 2)
        qc.h(0)
        qc.h(0)
        qc.measure([0, 1], [0, 1])
        GenericBackendV2(2, seed=1).run(qc, shots=20, seed_simulator=1).result()

    run = record_and_analyze(body)
    assert _s10(run) == []
    assert run.coverage.checks["S10"] == "n/a: no circuits run on an ideal simulator in this run"
