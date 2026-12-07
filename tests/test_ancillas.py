"""S10: an ancilla still entangled when a gate makes the qubits it is entangled with interfere."""

from __future__ import annotations

import pytest
from _helpers import record_and_analyze
from qiskit import AncillaRegister, ClassicalRegister, QuantumCircuit, QuantumRegister
from qiskit.providers.basic_provider import BasicSimulator
from qiskit.qpy import QPY_VERSION

from qisdebug.core.budget import Budget
from qisdebug.core.config import Config
from qisdebug.core.model import Finding, Register, Run
from qisdebug.qiskit import convert, shadow

pytestmark = pytest.mark.rule("S10")


def _circuit(data: int = 2, ancillas: int = 1) -> QuantumCircuit:
    """Return a circuit of ``data`` qubits, then an ancilla register, and a classical bit each."""
    return QuantumCircuit(
        QuantumRegister(data, "q"), AncillaRegister(ancillas, "anc"), ClassicalRegister(data, "c")
    )


def _declared(qc: QuantumCircuit) -> dict[int, str]:
    """Return the ancillas the recording marks in ``qc``'s registers, as S10 reads them."""
    qregs, _ = convert.registers(qc)
    return {
        qubit: f"{register.name}[{position}]"
        for register in qregs
        if register.ancilla
        for position, qubit in enumerate(register.bits)
    }


def _leak(qc: QuantumCircuit) -> list[shadow.AncillaLeak] | None:
    data = convert.qpy_b64(qc)
    assert data is not None
    found = shadow.ancilla_leak(data, _declared(qc), Budget(Config()))
    assert not isinstance(found, shadow.Skip)
    return found


def _s10(run: Run) -> list[Finding]:
    return [f for f in run.findings if f.rule == "S10"]


def test_an_and_left_in_the_ancilla_before_h_gates_is_found() -> None:
    """The oracle's AND stays in the ancilla when the next layer of ``h`` gates runs."""
    qc = _circuit()
    qc.h([0, 1])
    qc.ccx(0, 1, 2)
    qc.z(2)
    qc.h([0, 1])
    qc.measure([0, 1], [0, 1])
    [leak] = _leak(qc) or []
    assert (leak.ancilla, leak.label, leak.partner) == (2, "anc[0]", 0)
    assert (leak.entangled_by, leak.position) == (3, 4)


def test_an_uncomputed_ancilla_is_not_found() -> None:
    """Applying the ``ccx`` again returns the ancilla to |0⟩ before the ``h`` gates."""
    qc = _circuit()
    qc.h([0, 1])
    qc.ccx(0, 1, 2)
    qc.z(2)
    qc.ccx(0, 1, 2)
    qc.h([0, 1])
    qc.measure([0, 1], [0, 1])
    assert _leak(qc) == []


def test_circuits_without_an_unmeasured_ancilla_are_not_examined() -> None:
    """A plain register, and an ancilla the circuit measures (a syndrome bit), are not examined."""
    plain = QuantumCircuit(3, 2)
    plain.h([0, 1])
    plain.ccx(0, 1, 2)
    plain.h([0, 1])
    plain.measure([0, 1], [0, 1])
    assert _leak(plain) is None
    syndrome = _circuit(ancillas=1)
    syndrome.add_register(ClassicalRegister(1, "s"))
    syndrome.cx(0, 2)
    syndrome.cx(1, 2)
    syndrome.measure(2, 2)
    assert _leak(syndrome) is None


def test_what_cannot_spoil_interference_is_not_found() -> None:
    """Measurements alone after the ancilla, a |−⟩ ancilla, and gates that permute are fine."""
    measured_next = _circuit()
    measured_next.h(0)
    measured_next.cx(0, 2)
    measured_next.measure([0, 1], [0, 1])
    kickback = _circuit()
    kickback.x(2)
    kickback.h([0, 1, 2])
    kickback.cx(0, 2)
    kickback.h([0, 1])
    kickback.measure([0, 1], [0, 1])
    permuted = _circuit()
    permuted.h(0)
    permuted.cx(0, 2)
    permuted.cx(0, 1)
    permuted.z(0)
    permuted.measure([0, 1], [0, 1])
    assert _leak(measured_next) == _leak(kickback) == _leak(permuted) == []


def test_mixing_gates_on_the_ancilla_itself_are_part_of_computing_it() -> None:
    """``h``-``cz``-``h`` into the ancilla, done and undone, leaves nothing behind."""
    qc = _circuit()
    qc.h(0)
    for _ in range(2):
        qc.h(2)
        qc.cz(0, 2)
        qc.h(2)
    qc.h(0)
    qc.measure([0, 1], [0, 1])
    assert _leak(qc) == []


def test_the_finding_sits_where_the_ancilla_was_left_and_names_the_gate_that_needed_it() -> None:
    """Recorded, the problem is at the oracle's line, related to the ``h`` line in the caller."""

    def oracle(qc: QuantumCircuit) -> None:
        qc.ccx(0, 1, 2)

    def body() -> None:
        qc = _circuit()
        qc.h([0, 1])
        oracle(qc)
        qc.h([0, 1])
        qc.measure([0, 1], [0, 1])
        BasicSimulator().run(qc, shots=20, seed_simulator=1).result().get_counts()

    run = record_and_analyze(body)
    [finding] = _s10(run)
    assert finding.severity == "problem" and finding.at is not None
    assert finding.at.function.endswith("oracle")
    assert [loc.function.rsplit(".", 1)[-1] for loc in finding.related] == ["body"]
    assert "ancilla `anc[0]` (qubit 2) is left entangled with qubit 0" in finding.message
    assert run.coverage.checks["S10"] == "problem"


def test_a_run_with_no_ancilla_says_so() -> None:
    """Without an AncillaRegister the coverage entry is n/a, not ok."""

    def body() -> None:
        qc = QuantumCircuit(3, 2)
        qc.h([0, 1])
        qc.ccx(0, 1, 2)
        qc.h([0, 1])
        qc.measure([0, 1], [0, 1])
        BasicSimulator().run(qc, shots=20, seed_simulator=1).result().get_counts()

    run = record_and_analyze(body)
    assert _s10(run) == []
    assert run.coverage.checks["S10"].startswith("n/a")


def test_the_recording_marks_ancilla_registers() -> None:
    """The mark comes from the live circuit, which every Qiskit 2 version keeps."""
    qregs, _ = convert.registers(_circuit())
    assert qregs == [
        Register(name="q", bits=[0, 1]),
        Register(name="anc", bits=[2], ancilla=True),
    ]


@pytest.mark.skipif(QPY_VERSION < 18, reason="QPY before Qiskit 2.6 drops the ancilla type")
def test_a_run_file_without_the_mark_still_finds_ancillas_its_qpy_kept() -> None:
    """Run files from before schema 8 carry no mark; QPY from Qiskit 2.6 on keeps the type."""
    qc = _circuit()
    qc.h([0, 1])
    qc.ccx(0, 1, 2)
    qc.h([0, 1])
    qc.measure([0, 1], [0, 1])
    data = convert.qpy_b64(qc)
    assert data is not None
    found = shadow.ancilla_leak(data, {}, Budget(Config()))
    assert isinstance(found, list) and [leak.label for leak in found] == ["anc[0]"]
