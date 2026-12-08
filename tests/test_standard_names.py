"""S14: a gate of the user's own named like a standard gate, which backends run instead."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from _helpers import record_and_analyze
from qiskit import QuantumCircuit, transpile
from qiskit.circuit import Parameter
from qiskit.circuit.library import HGate, MCXGate, PhaseGate, QFTGate, UnitaryGate, XGate
from qiskit.providers.basic_provider import BasicSimulator

from qisdebug.core.model import Finding, Run
from qisdebug.qiskit import convert, gate_names, shadow, statevector


def _named(name: str, width: int, *gates: tuple[str, list[int]]) -> QuantumCircuit:
    """Return a circuit called ``name`` holding ``gates``, to be turned into a gate."""
    circuit = QuantumCircuit(width, name=name)
    for gate, qubits in gates:
        getattr(circuit, gate)(*qubits)
    return circuit


def _shadowed(circuit: QuantumCircuit) -> dict[int, gate_names.ShadowedGate]:
    """Return what :func:`shadow.shadowed_gates` finds in ``circuit``."""
    data = convert.qpy_b64(circuit)
    assert data is not None
    found = shadow.shadowed_gates(data)
    assert isinstance(found, dict)
    return found


def _s14(run: Run) -> list[Finding]:
    """Return ``run``'s S14 findings."""
    return [f for f in run.findings if f.rule == "S14"]


def test_a_gate_named_h_that_flips_is_found() -> None:
    """Its definition is an X, not a Hadamard."""
    qc = QuantumCircuit(1)
    qc.append(_named("h", 1, ("x", [0])).to_gate(), [0])
    assert _shadowed(qc) == {0: gate_names.ShadowedGate("h", "HGate", [])}


def test_a_gate_named_like_a_standard_one_is_found_inside_a_definition() -> None:
    """Unrolling ``outer`` reaches the gate named ``h``."""
    inner = _named("h", 1, ("x", [0])).to_gate()
    outer = QuantumCircuit(1, name="outer")
    outer.append(inner, [0])
    qc = QuantumCircuit(1)
    qc.append(outer.to_gate(), [0])
    assert _shadowed(qc) == {0: gate_names.ShadowedGate("h", "HGate", ["outer"])}


def test_an_instruction_named_reset_is_found() -> None:
    """Directives are known by name too."""
    qc = QuantumCircuit(1)
    qc.append(_named("reset", 1, ("x", [0])).to_instruction(), [0])
    assert _shadowed(qc)[0].standard == "Reset"


def test_gates_that_do_what_their_name_says_are_not_found() -> None:
    """Library gates, controlled and labelled gates, and own gates equal to the standard one."""
    theta = Parameter("theta")
    qc = QuantumCircuit(3)
    qc.append(MCXGate(2), [0, 1, 2])
    qc.append(XGate().control(2), [0, 1, 2])
    qc.append(PhaseGate(0.3).control(), [0, 1])
    qc.append(HGate(label="mine"), [0])
    qc.append(HGate().inverse(), [0])
    qc.append(UnitaryGate(np.array([[0, 1], [1, 0]])), [0])
    qc.append(QFTGate(3), [0, 1, 2])
    qc.append(_named("h", 1, ("h", [0])).to_gate(), [0])
    qc.append(_named("swap", 2, ("cx", [0, 1]), ("cx", [1, 0]), ("cx", [0, 1])).to_gate(), [0, 1])
    rz = QuantumCircuit(1, name="rz")
    rz.rz(theta, 0)
    qc.append(rz.to_gate(), [0])
    qc.barrier()
    assert not _shadowed(qc)


def test_a_misnamed_gate_that_ran_is_a_problem_at_its_line() -> None:
    """The simulator runs a Hadamard for the gate named ``h``."""

    def body() -> None:
        flip = QuantumCircuit(1, name="h")
        flip.x(0)
        qc = QuantumCircuit(1, 1)
        qc.append(flip.to_gate(), [0])
        qc.measure(0, 0)
        BasicSimulator().run(qc, shots=20, seed_simulator=1).result()

    run = record_and_analyze(body)
    (finding,) = _s14(run)
    assert finding.severity == "problem"
    assert "`h`" in finding.message and "HGate" in finding.message
    assert finding.at is not None and finding.at.function.endswith("body")
    source = Path(finding.at.file).read_text(encoding="utf-8").splitlines()
    assert "qc.append" in source[finding.at.line - 1]


def test_a_misnamed_gate_that_never_ran_is_not_checked() -> None:
    """Only circuits that ran are examined; nothing ran, so S14 has nothing to check."""

    def body() -> None:
        qc = QuantumCircuit(1)
        qc.append(_named("h", 1, ("x", [0])).to_gate(), [0])

    run = record_and_analyze(body)
    assert not _s14(run)
    assert run.coverage.checks["S14"].startswith("n/a")


def test_aer_simulation_follows_the_definition_of_a_misnamed_gate() -> None:
    """qisdebug's own simulator must not run a CZ for a gate of the user's named ``cz``."""
    pytest.importorskip("qiskit_aer")
    gate = _named("cz", 2, ("x", [1])).to_gate()
    state = statevector.run(statevector.zero_state(2), [(gate, [0, 1])], 2, use_aer=True)
    assert np.isclose(abs(state[2]), 1.0)


def test_a_transpile_that_kept_the_definition_is_not_reported_by_p5() -> None:
    """At optimisation level 2 the blocks are re-synthesised from their matrices: no P5."""
    pytest.importorskip("qiskit_aer")

    def body() -> None:
        oracle = _named("cz", 2, ("x", [1]), ("cz", [0, 1]), ("x", [1]))
        qc = QuantumCircuit(2, 2)
        qc.h([0, 1])
        qc.append(oracle.to_gate(), [0, 1])
        qc.h([0, 1])
        qc.measure([0, 1], [0, 1])
        sim = BasicSimulator()
        sim.run(transpile(qc, sim, optimization_level=2), shots=20, seed_simulator=1).result()

    assert not [f for f in record_and_analyze(body).findings if f.rule == "P5"]


def test_a_gate_with_a_parameter_bound_at_run_time_is_compared_at_a_value() -> None:
    """An own ``rz`` doing ``ry(t)`` differs for almost any t; one doing ``rz(t)`` does not."""
    theta = Parameter("theta")
    wrong = QuantumCircuit(1, name="rz")
    wrong.ry(theta, 0)
    right = QuantumCircuit(1, name="rz")
    right.rz(theta, 0)
    qc = QuantumCircuit(1)
    qc.append(wrong.to_gate(), [0])
    qc.append(right.to_gate(), [0])
    assert _shadowed(qc) == {0: gate_names.ShadowedGate("rz", "RZGate", [])}


def _with_backend_names(
    circuit: QuantumCircuit, names: set[str]
) -> dict[int, gate_names.ShadowedGate]:
    """Return what :func:`shadow.shadowed_gates` finds when the backend knows ``names``."""
    data = convert.qpy_b64(circuit)
    assert data is not None
    found = shadow.shadowed_gates(data, frozenset(names))
    assert isinstance(found, dict)
    return found


def test_a_gate_named_like_a_backend_instruction_is_compared_with_it() -> None:
    """An own ``mcx`` flipping on zeros differs from Aer's mcx; an own Toffoli named so does not."""
    zeros = QuantumCircuit(3, name="mcx")
    zeros.x([0, 1])
    zeros.ccx(0, 1, 2)
    zeros.x([0, 1])
    toffoli = QuantumCircuit(3, name="mcx")
    toffoli.ccx(0, 1, 2)
    qc = QuantumCircuit(3)
    qc.append(zeros.to_gate(), [0, 1, 2])
    qc.append(toffoli.to_gate(), [0, 1, 2])
    qc.append(MCXGate(2), [0, 1, 2])
    assert _with_backend_names(qc, {"mcx"}) == {0: gate_names.ShadowedGate("mcx", "mcx", [])}
    assert not _with_backend_names(qc, set())


def test_a_backend_instruction_without_a_matrix_is_found_uncompared() -> None:
    """``kraus`` has no matrix to compare with: the gate is reported as not compared."""
    qc = QuantumCircuit(1)
    qc.append(_named("kraus", 1, ("x", [0])).to_gate(), [0])
    assert _with_backend_names(qc, {"kraus"}) == {
        0: gate_names.ShadowedGate("kraus", "kraus", [], compared=False)
    }


def _aer_run(gate_name: str) -> Run:
    """Record an X built as a gate named ``gate_name``, transpiled for Aer and run there."""
    aer = pytest.importorskip("qiskit_aer")

    def body() -> None:
        qc = QuantumCircuit(1, 1)
        qc.append(_named(gate_name, 1, ("x", [0])).to_gate(), [0])
        qc.measure(0, 0)
        sim = aer.AerSimulator(seed_simulator=1)
        sim.run(transpile(qc, sim, optimization_level=1), shots=20).result()

    return record_and_analyze(body)


def test_a_name_aer_runs_silently_without_a_matrix_is_a_problem() -> None:
    """Aer runs a gate named ``kraus`` as its own instruction."""
    (finding,) = _s14(_aer_run("kraus"))
    assert finding.severity == "problem" and "knows by name: it runs" in finding.message


def test_another_name_the_backend_knows_is_a_warning() -> None:
    """``cu2`` is an Aer instruction with no matrix to compare: the backend may run its own."""
    (finding,) = _s14(_aer_run("cu2"))
    assert finding.severity == "warning" and "may run" in finding.message
