"""C3, a counts key no outcome can have, and S11, a ``ctrl_state`` read the wrong way."""

from __future__ import annotations

from _helpers import record_and_analyze
from qiskit import ClassicalRegister, QuantumCircuit, QuantumRegister
from qiskit.circuit.library import MCXGate
from qiskit.primitives import BitArray, StatevectorSampler
from qiskit.providers.basic_provider import BasicSimulator

from qisdebug.core.model import Finding, Run

SIM = BasicSimulator()


def _rule(run: Run, rule: str) -> list[Finding]:
    """Return ``run``'s findings from ``rule``."""
    return [f for f in run.findings if f.rule == rule]


def _flags() -> QuantumCircuit:
    """Return a Bell pair measured into two one-bit registers, ``a`` then ``b``."""
    registers = (ClassicalRegister(1, "a"), ClassicalRegister(1, "b"))
    qc = QuantumCircuit(QuantumRegister(2, "q"), *registers)
    qc.h(0)
    qc.cx(0, 1)
    qc.measure([0, 1], [0, 1])
    return qc


def test_a_key_without_the_register_space_is_a_problem() -> None:
    """``'11'`` never matches ``'1 1'``; the message gives the key in the right form."""

    def body() -> None:
        counts = SIM.run(_flags(), shots=20, seed_simulator=1).result().get_counts()
        counts.get("11", 0)

    [finding] = _rule(record_and_analyze(body), "C3")
    assert finding.severity == "problem"
    assert "`'b b'`" in finding.message and "Did you mean `'1 1'`?" in finding.message
    assert "`b` (1 bit), a space, then `a` (1 bit)" in finding.message


def test_a_key_of_the_wrong_width_after_measure_all() -> None:
    """``measure_all()`` over a register doubles every key; a two-bit key never matches."""

    def body() -> None:
        qc = QuantumCircuit(2, 2)
        qc.h(0)
        qc.measure([0, 1], [0, 1])
        qc.measure_all()
        counts = SIM.run(qc, shots=20, seed_simulator=1).result().get_counts()
        counts.get("01", 0)

    [finding] = _rule(record_and_analyze(body), "C3")
    assert "`'bb bb'`" in finding.message and "Did you mean" not in finding.message


def test_keys_of_the_right_form_are_not_reported() -> None:
    """A spaced key, a missing but well-formed one, and a key read twice in a loop are fine."""

    def body() -> None:
        counts = SIM.run(_flags(), shots=20, seed_simulator=1).result().get_counts()
        for key in ("1 1", "0 1", "1 0"):
            counts.get(key, 0)

    run = record_and_analyze(body)
    assert not _rule(run, "C3") and run.coverage.checks["C3"] == "ok: 3 counts lookups checked"


def test_sampler_keys_are_joined_or_one_register() -> None:
    """``join_data()`` keys have no spaces; one register's keys hold that register alone."""

    def body() -> None:
        result = StatevectorSampler(seed=1).run([_flags()], shots=20).result()[0]
        joined = result.join_data()
        assert isinstance(joined, BitArray)
        joined.get_counts().get("11", 0)
        result.data["a"].get_counts().get("1", 0)
        joined.get_counts().get("1 1", 0)
        result.data["b"].get_counts().get("01", 0)

    findings = _rule(record_and_analyze(body), "C3")
    assert [f.evidence["key"] for f in findings] == ["1 1", "01"]
    assert "Did you mean `'11'`?" not in findings[0].message


def test_a_lookup_repeated_on_one_line_is_reported_once() -> None:
    """A wrong key read in a loop is one finding, not one per shot batch."""

    def body() -> None:
        for _ in range(3):
            SIM.run(_flags(), shots=10, seed_simulator=1).result().get_counts().get("11", 0)

    assert len(_rule(record_and_analyze(body), "C3")) == 1


def _flag_on(first: int, ctrl_state: str) -> QuantumCircuit:
    """Return ``x`` on qubit ``first``, then an MCX on qubits 0 and 1 with ``ctrl_state``."""
    qc = QuantumCircuit(3, 1)
    qc.x(first)
    qc.append(MCXGate(2, ctrl_state=ctrl_state), [0, 1, 2])
    qc.measure(2, 0)
    return qc


def _sample(*circuits: QuantumCircuit) -> None:
    """Sample ``circuits`` in one Sampler run."""
    StatevectorSampler(seed=1).run(list(circuits), shots=10).result()


def test_a_control_state_met_only_reversed_is_a_warning() -> None:
    """Qubit 0 is 1, ``"10"`` waits for qubit 1: the gate never acts, ``"01"`` would."""
    [finding] = _rule(record_and_analyze(lambda: _sample(_flag_on(0, "10"))), "S11")
    assert finding.severity == "warning"
    assert 'ctrl_state="10"' in finding.message and "qubit 0=0, qubit 1=1" in finding.message
    assert finding.evidence["reversed"] == "01" and finding.evidence["p_reversed"] == 1.0


def test_a_control_state_that_is_met_is_not_reported() -> None:
    """``"01"`` with qubit 0 set acts on every shot."""
    run = record_and_analyze(lambda: _sample(_flag_on(0, "01")))
    assert not _rule(run, "S11")
    assert run.coverage.checks["S11"] == "ok: 1 gate with an open control that ran checked"


def test_a_gate_tried_on_several_inputs_is_not_reported() -> None:
    """A truth table: the gate does not act on one input but does on another."""
    run = record_and_analyze(lambda: _sample(_flag_on(0, "10"), _flag_on(1, "10")))
    assert not _rule(run, "S11")


def test_a_palindromic_or_unreachable_state_is_not_reported() -> None:
    """``"00"`` reads the same reversed; ``"11"`` with neither reversal reachable says nothing."""

    def body() -> None:
        qc = QuantumCircuit(3, 1)
        qc.x([0, 1])
        qc.append(MCXGate(2, ctrl_state="00"), [0, 1, 2])
        qc.measure(2, 0)
        _sample(qc, _flag_on(2, "10"))

    assert not _rule(record_and_analyze(body), "S11")


def _ghz_two_measured() -> QuantumCircuit:
    """Return a three-qubit GHZ state whose third qubit is never measured."""
    qc = QuantumCircuit(3, 3)
    qc.h(0)
    qc.cx(0, 1)
    qc.cx(1, 2)
    qc.measure([0, 1], [0, 1])
    return qc


def test_a_key_that_needs_an_unmeasured_bit_is_a_problem() -> None:
    """Classical bit 2 is never written, so ``'111'`` never occurs; the finding names the bit."""

    def body() -> None:
        counts = SIM.run(_ghz_two_measured(), shots=20, seed_simulator=1).result().get_counts()
        counts.get("111", 0)

    [finding] = _rule(record_and_analyze(body), "C3")
    assert finding.severity == "problem" and finding.evidence["unwritten"] == ["c[2]"]
    assert "needs `c[2]` to read 1, but nothing measures into that bit" in finding.message


def test_a_zero_on_an_unmeasured_bit_is_fine() -> None:
    """``'011'`` reads the unwritten bit as 0, which it is in every shot."""

    def body() -> None:
        counts = SIM.run(_ghz_two_measured(), shots=20, seed_simulator=1).result().get_counts()
        counts.get("011", 0)

    assert not _rule(record_and_analyze(body), "C3")


def test_a_sampler_register_key_needs_its_own_bits() -> None:
    """One register's keys map to that register's bits: ``c[2]`` again, through the Sampler."""

    def body() -> None:
        result = StatevectorSampler(seed=1).run([_ghz_two_measured()], shots=20).result()[0]
        result.data["c"].get_counts().get("100", 0)

    [finding] = _rule(record_and_analyze(body), "C3")
    assert finding.evidence["unwritten"] == ["c[2]"]
