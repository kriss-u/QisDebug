"""Side-by-side comparisons for findings that compare two circuits (E2 and P5)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from _helpers import record_path
from qiskit import QuantumCircuit
from qiskit.providers.basic_provider import BasicSimulator

from qisdebug.core import analyzer, comparison, runfile
from qisdebug.core.config import Config
from qisdebug.core.errors import QisDebugError


def _chain(refactor: bool = False, swap: bool = False) -> Callable[[], None]:
    """Return a body running a 3-qubit chain; ``refactor`` keeps outcomes, ``swap`` changes them."""

    def body() -> None:
        qc = QuantumCircuit(3, 3, name="chain")
        qc.h(0)
        if refactor:
            qc.h(1)
            qc.cz(0, 1)
            qc.h(1)
        else:
            qc.cx(0, 1)
        qc.ry(0.7, 2)
        if swap:
            qc.cx(2, 1)
        else:
            qc.cx(1, 2)
        qc.measure(range(3), range(3))
        BasicSimulator().run(qc, shots=200, seed_simulator=3).result()

    return body


def _e2() -> tuple[Path, comparison.Comparison]:
    """Record a baseline and a changed run, analyse the second against it, compare its E2."""
    baseline = record_path(_chain())
    path = record_path(_chain(refactor=True, swap=True))
    run = analyzer.analyze(path, force=True, config=Config(baseline=baseline))
    finding = next(f for f in run.findings if f.rule == "E2")
    return baseline, comparison.comparison(path, run, finding.id)


def test_e2_shows_the_baseline_next_to_this_run() -> None:
    """Both circuits, the gate on each side, outcomes, and cursors after the parting gate."""
    baseline, compared = _e2()
    assert compared.before.title == f"baseline ({baseline.name})"
    assert compared.after.title == "this run"
    assert [op.name for op in compared.before.program.ops][:3] == ["h", "cx", "ry"]
    assert compared.before.target == (3, 3) and compared.after.target == (5, 5)
    assert compared.start == (4, 6)
    assert compared.distance is not None and compared.distance > 0.1
    assert compared.before.outcomes and compared.after.outcomes


def test_e2_cursors_move_together_through_an_edit() -> None:
    """Past the refactor (3 gates for 1) the baseline is one position on; inside it, it waits."""
    _, compared = _e2()
    assert list(compared.aligned or [])[:7] == [0, 1, 1, 1, 2, 3, 4]


def test_e2_states_agree_before_the_bug_and_not_after() -> None:
    """The refactor leaves the state as it was; the swapped CX changes it."""
    _, compared = _e2()
    aligned = list(compared.aligned or [])
    before_bug = comparison.pair_state(compared, (aligned[4], 4))
    after_bug = comparison.pair_state(compared, compared.start)
    assert before_bug.fidelity is not None and before_bug.fidelity > comparison.AGREE
    assert after_bug.fidelity is not None and after_bug.fidelity < 0.9


def test_p5_shows_the_built_circuit_next_to_the_transpiled_one() -> None:
    """A pass that drops a CX: the built circuit has it, the transpiled one does not."""
    from qiskit.circuit.library import CXGate
    from qiskit.transpiler import PassManager, TransformationPass

    class DropCX(TransformationPass):  # pylint: disable=too-few-public-methods
        # A transpiler pass has one public method by design: run.
        """Remove every CX (wrongly)."""

        def run(self, dag: Any) -> Any:
            """Remove the CX nodes."""
            for node in list(dag.op_nodes()):
                if isinstance(node.op, CXGate):
                    dag.remove_op_node(node)
            return dag

    def body() -> None:
        qc = QuantumCircuit(2, 2)
        qc.h(0)
        qc.cx(0, 1)
        qc.measure([0, 1], [0, 1])
        PassManager([DropCX()]).run(qc)

    path = record_path(body)
    run = analyzer.analyze(path, force=True)
    finding = next(f for f in run.findings if f.rule == "P5")
    compared = comparison.comparison(path, run, finding.id)
    assert (compared.before.title, compared.after.title) == ("as built", "transpiled")
    assert "cx" in [op.name for op in compared.before.program.ops]
    assert "cx" not in [op.name for op in compared.after.program.ops]
    assert compared.aligned is None and compared.start == (4, compared.after.length)
    assert dict(compared.before.outcomes) == pytest.approx({"00": 0.5, "11": 0.5})
    assert dict(compared.after.outcomes) == pytest.approx({"00": 0.5, "01": 0.5})


def test_a_finding_without_a_second_circuit_is_refused() -> None:
    """Asking to compare an S-rule finding says it compares nothing."""

    def body() -> None:
        qc = QuantumCircuit(2, 2)
        qc.h(0)
        qc.measure(0, 0)
        qc.x(0)
        BasicSimulator().run(qc, shots=10).result()

    path = record_path(body)
    run = analyzer.analyze(path, force=True)
    assert run.findings
    with pytest.raises(QisDebugError, match="does not compare two circuits"):
        comparison.comparison(path, run, run.findings[0].id)


def test_the_baseline_run_is_read_once() -> None:
    """Stepping reads the baseline file once, while it is unchanged."""
    baseline, compared = _e2()
    assert comparison.load(baseline) is comparison.load(baseline)
    assert runfile.read(baseline).manifest.started == comparison.load(baseline).manifest.started
    assert Path(compared.before.run) == baseline.resolve()
