"""P5: whether a transpiled circuit does what its source does, and which pass broke it."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import numpy as np
import pytest
from _helpers import drop_cx, record_and_analyze, rules
from qiskit import QuantumCircuit, transpile
from qiskit.circuit import Parameter
from qiskit.circuit.library import QFTGate
from qiskit.providers.fake_provider import GenericBackendV2

from qisdebug.core.adapter import Skip
from qisdebug.core.budget import Budget
from qisdebug.core.config import Config
from qisdebug.qiskit import convert, equivalence, shadow, statevector

LINE = GenericBackendV2(
    6, coupling_map=[[i, i + 1] for i in range(5)] + [[i + 1, i] for i in range(5)], seed=3
)
BUDGET = Budget(Config())


def _built(measure: bool = True) -> QuantumCircuit:
    """A 4-qubit circuit with a library gate, rotations and (optionally) final measurements."""
    qc = QuantumCircuit(4, 4)
    qc.h(0)
    for q in range(3):
        qc.cx(q, q + 1)
    qc.append(QFTGate(4), range(4))
    qc.rz(0.4, 2)
    qc.cp(0.9, 0, 3)
    if measure:
        qc.measure(range(4), range(4))
    return qc


def _with_aer(monkeypatch: pytest.MonkeyPatch, use_aer: bool) -> None:
    """Make the simulator use Aer or plain numpy."""
    if use_aer:
        pytest.importorskip("qiskit_aer")
    monkeypatch.setattr(statevector, "aer_installed", lambda: use_aer)


@pytest.mark.parametrize("use_aer", [True, False])
@pytest.mark.parametrize("measure", [True, False])
@pytest.mark.parametrize("level", [0, 1, 2, 3])
def test_correct_transpiles_are_equivalent(
    monkeypatch: pytest.MonkeyPatch, use_aer: bool, measure: bool, level: int
) -> None:
    """Routing, layout and every optimisation level keep the circuit's behaviour.

    Level 3 drops diagonal gates and swaps before measurements, which
    changes the state but no outcome: measured circuits are compared by
    their outcomes.
    """
    _with_aer(monkeypatch, use_aer)
    source = _built(measure)
    transpiled = transpile(source, LINE, optimization_level=level, seed_transpiler=5)
    verdict = equivalence.compare(source, transpiled, BUDGET)
    assert isinstance(verdict, equivalence.Verdict) and verdict.equivalent, verdict


def _rebuilt(
    transpiled: QuantumCircuit,
    keep: Callable[[int, Any], bool] = lambda i, g: True,
    measures: Callable[[list[tuple[Any, Any]]], list[tuple[Any, Any]]] = lambda m: m,
    extra: Callable[[QuantumCircuit], object] | None = None,
) -> QuantumCircuit:
    """Return ``transpiled`` with some gates dropped, measurements changed or gates added."""
    out = transpiled.copy_empty_like()
    gates = [i for i in transpiled.data if i.operation.name != "measure"]
    pairs = [(i.qubits[0], i.clbits[0]) for i in transpiled.data if i.operation.name == "measure"]
    for index, gate in enumerate(gates):
        if keep(index, gate):
            out.append(gate)
    if extra is not None:
        extra(out)
    for qubit, clbit in measures(pairs):
        out.measure(qubit, clbit)
    return out


def test_broken_transpiles_are_caught() -> None:
    """A dropped gate, rotated measurements and a dirty ancilla each make it inequivalent."""
    measured = _built()
    isa = transpile(measured, LINE, optimization_level=1, seed_transpiler=5)
    first_sx = next(i for i, g in enumerate(isa.data) if g.operation.name == "sx")
    dropped = _rebuilt(isa, keep=lambda i, g: i != first_sx)
    rotated = _rebuilt(isa, measures=lambda m: [(q, c) for (q, _), (_, c) in zip(m, m[1:] + m[:1])])
    unmeasured = _built(measure=False)
    plain = transpile(unmeasured, LINE, optimization_level=1, seed_transpiler=5)
    assert plain.layout is not None
    ends = plain.layout.final_index_layout()
    ancilla = next(q for q in range(plain.num_qubits) if q not in ends)
    dirty = _rebuilt(plain, extra=lambda c: c.x(ancilla))
    for source, broken in ((measured, dropped), (measured, rotated), (unmeasured, dirty)):
        verdict = equivalence.compare(source, broken, BUDGET)
        assert isinstance(verdict, equivalence.Verdict) and not verdict.equivalent


def test_a_global_phase_is_not_a_difference() -> None:
    """Changing only the global phase keeps the circuits equivalent."""
    source = _built(measure=False)
    isa = transpile(source, LINE, optimization_level=1, seed_transpiler=5)
    shifted = isa.copy()
    shifted.global_phase += 1.1
    verdict = equivalence.compare(source, shifted, BUDGET)
    assert isinstance(verdict, equivalence.Verdict) and verdict.equivalent


def test_dynamic_circuits_are_skipped() -> None:
    """A measurement part way through means the circuits cannot be compared this way."""
    qc = QuantumCircuit(2, 2)
    qc.h(0)
    qc.measure(0, 0)
    qc.cx(0, 1)
    qc.measure(1, 1)
    verdict = equivalence.compare(qc, qc.copy(), BUDGET)
    assert isinstance(verdict, Skip) and "dynamic" in verdict.reason


def test_a_custom_pass_that_breaks_the_circuit_is_named() -> None:
    """P5 reports the transpile line and, by bisecting snapshots, the pass that broke it.

    Passes that change the circuit correctly run before and after the bad
    one, so the bisection has to pick the middle snapshot.
    """
    from qiskit.circuit.library import HGate
    from qiskit.transpiler import PassManager
    from qiskit.transpiler.passes import InverseCancellation, RemoveBarriers

    def body() -> None:
        qc = QuantumCircuit(2, 2)
        qc.h(0)
        qc.barrier()
        qc.cx(0, 1)
        qc.h(1)
        qc.h(1)
        qc.measure([0, 1], [0, 1])
        passes = [RemoveBarriers(), drop_cx(), InverseCancellation([HGate()])]
        PassManager(passes).run(qc)

    run = record_and_analyze(body)
    assert ("P5", "problem") in rules(run)
    finding = next(f for f in run.findings if f.rule == "P5")
    assert "`DropCX`" in finding.message and finding.evidence["pass"] == "DropCX"


def test_aer_walks_run_library_gates() -> None:
    """A long walk through a circuit with a library gate (unknown to Aer) still works.

    Aer gets such a gate as its matrix; 1.0.0b1 sent it as is, so the state
    at the cursor of such a circuit came back "cannot simulate exactly".
    """
    pytest.importorskip("qiskit_aer")
    qc = QuantumCircuit(4)
    qc.h(range(4))
    qc.append(QFTGate(4), range(4))
    for layer in range(30):
        qc.rz(0.1 * layer, layer % 4)
    data = convert.qpy_b64(qc)
    assert data is not None
    walked = shadow.evolve(data, None, len(qc.data), BUDGET, lambda: True)
    assert not isinstance(walked, Skip)
    expected = shadow.prefix_state(data, None, BUDGET)
    assert isinstance(expected, np.ndarray) and np.allclose(walked.amplitudes, expected)


def test_resets_before_any_gate_do_not_make_a_circuit_dynamic() -> None:
    """A circuit that resets fresh qubits first is compared, not skipped as dynamic."""
    qc = QuantumCircuit(3, 3)
    qc.reset([0, 1, 2])
    qc.x([0, 1])
    qc.ccx(0, 1, 2)
    qc.measure([0, 1, 2], [0, 1, 2])
    verdict = equivalence.compare(qc, transpile(qc, LINE, seed_transpiler=1), BUDGET)
    assert isinstance(verdict, equivalence.Verdict) and verdict.equivalent


def test_a_multi_controlled_gate_built_with_an_idle_helper_qubit_is_equivalent() -> None:
    """Qiskit may build an ``mcx`` with an idle qubit as a helper, since it starts at ``|0⟩``.

    A comparison on random inputs called these transpiles broken (found in
    the LintQ programs); runs start from all zeros, so they are not.
    """
    from qiskit.providers.basic_provider import BasicSimulator

    for measure in (True, False):
        qc = QuantumCircuit(5, 1)
        qc.h([0, 1, 2])
        qc.mcx([0, 1, 2], 3)
        if measure:
            qc.measure(3, 0)
        verdict = equivalence.compare(qc, transpile(qc, BasicSimulator()), BUDGET)
        assert isinstance(verdict, equivalence.Verdict) and verdict.equivalent, verdict


def test_free_parameters_are_compared_at_fixed_values() -> None:
    """A correct transpile of a parameterised circuit passes, and a broken one is reported."""
    a, b = Parameter("a"), Parameter("b")
    qc = QuantumCircuit(3)
    qc.ry(a, 0)
    qc.cx(0, 2)
    qc.rz(2 * b + a, 2)
    qc.cx(0, 2)
    qc.rx(b.arcsin(), 1)
    verdict = equivalence.compare(qc, transpile(qc, LINE, seed_transpiler=1), BUDGET)
    assert isinstance(verdict, equivalence.Verdict) and verdict.equivalent
    broken = qc.copy_empty_like()
    for instruction in qc.data[:-1]:
        broken.append(instruction)
    verdict = equivalence.compare(qc, broken, BUDGET)
    assert isinstance(verdict, equivalence.Verdict) and not verdict.equivalent
    assert "fixed value given to each parameter" in verdict.difference
