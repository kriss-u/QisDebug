"""E2: a run compared with a known-good earlier run of the same script (the baseline)."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from _helpers import record_path, run_cli
from qiskit import QuantumCircuit
from qiskit.providers.basic_provider import BasicSimulator

from qisdebug.core import analyzer, runfile, viewer
from qisdebug.core.config import Config
from qisdebug.core.model import Run


def _against(baseline: Path, body: Callable[[], object]) -> Run:
    """Record ``body`` and analyse it against ``baseline``."""
    return analyzer.analyze(record_path(body), force=True, config=Config(baseline=baseline))


def _bell(swap: bool = False, name: str | None = "bell", shots: int = 500) -> Callable[[], None]:
    """Return a body that runs a Bell-like circuit; ``swap`` flips its CX, changing outcomes."""

    def body() -> None:
        qc = QuantumCircuit(2, 2, name=name)
        qc.h(0)
        qc.ry(0.7, 1)
        if swap:
            qc.cx(1, 0)
        else:
            qc.cx(0, 1)
        qc.measure([0, 1], [0, 1])
        BasicSimulator().run(qc, shots=shots, seed_simulator=3).result()

    return body


def _e2(run: Run) -> list[str]:
    return [f.message for f in run.findings if f.rule == "E2"]


def test_a_changed_circuit_is_reported_at_its_first_differing_gate() -> None:
    """Same named circuit, outcomes changed: E2 points at the gate that differs."""
    baseline = record_path(_bell())
    run = _against(baseline, _bell(swap=True))
    [message] = _e2(run)
    assert "'bell'" in message and "`cx` on qubits 1, 0" in message
    finding = next(f for f in run.findings if f.rule == "E2")
    assert finding.target is not None and finding.target.op_start == 2
    assert finding.evidence["baseline"] == baseline.name


def _chain(refactor: bool = False, swap: bool = False, angle: float = 0.7) -> Callable[[], None]:
    """Return a body running a 3-qubit chain; each flag changes one part of it."""

    def body() -> None:
        qc = QuantumCircuit(3, 3, name="chain")
        qc.h(0)
        if refactor:
            qc.h(1)
            qc.cz(0, 1)
            qc.h(1)
        else:
            qc.cx(0, 1)
        qc.ry(angle, 2)
        if swap:
            qc.cx(2, 1)
        else:
            qc.cx(1, 2)
        qc.measure(range(3), range(3))
        BasicSimulator().run(qc, shots=500, seed_simulator=3).result()

    return body


def _placed(run: Run) -> tuple[object, int | None, object]:
    """Return the E2 finding's gate, op index and how it was placed."""
    finding = next(f for f in run.findings if f.rule == "E2")
    target = finding.target.op_start if finding.target else None
    return finding.evidence.get("gate"), target, finding.evidence["placed_by"]


def test_a_refactor_before_the_bug_is_passed_over() -> None:
    """A refactor earlier in the circuit leaves the state as it was: E2 goes to the later bug.

    Comparing gates alone would point at the refactor, the first gate that
    differs; simulating both circuits shows the states part only at the
    swapped CX.
    """
    run = _against(record_path(_chain()), _chain(refactor=True, swap=True))
    assert _placed(run) == ("`cx` on qubits 2, 1", 5, "state")


def test_a_changed_angle_is_found() -> None:
    """Same gates, one angle changed: the gate lists align, the states do not."""
    run = _against(record_path(_chain()), _chain(refactor=True, angle=1.3))
    assert _placed(run) == ("`ry` on qubit 2", 4, "state")


def test_unnamed_circuits_are_matched_by_the_line_that_made_them() -> None:
    """Qiskit's generated names (circuit-12) differ between runs, so the line is used."""
    baseline = record_path(_bell(name=None))
    assert _e2(_against(baseline, _bell(name=None))) == []
    assert len(_e2(_against(baseline, _bell(name=None, swap=True)))) == 1


def test_same_outcomes_are_not_a_finding() -> None:
    """Rewriting the CX as H, CZ, H changes the gates but not the outcomes: nothing to report."""

    def refactored() -> None:
        qc = QuantumCircuit(2, 2, name="bell")
        qc.h(0)
        qc.ry(0.7, 1)
        qc.h(1)
        qc.cz(0, 1)
        qc.h(1)
        qc.measure([0, 1], [0, 1])
        BasicSimulator().run(qc, shots=500, seed_simulator=3).result()

    run = _against(record_path(_bell()), refactored)
    assert _e2(run) == [] and run.coverage.checks["E2"] == "ok: 1 circuit with a baseline checked"


def test_counts_are_compared_when_exact_outcomes_are_not_available() -> None:
    """With exact simulation over budget, a two-sample test on the counts decides."""
    baseline = record_path(_bell(shots=4000))
    tiny = Config(baseline=baseline, max_sim_memory=1)
    same = analyzer.analyze(record_path(_bell(shots=4000)), force=True, config=tiny)
    changed = analyzer.analyze(record_path(_bell(swap=True, shots=4000)), force=True, config=tiny)
    assert _e2(same) == []
    assert len(_e2(changed)) == 1 and "the counts disagree" in _e2(changed)[0]


def test_without_a_baseline_the_check_does_not_apply(tmp_path: Path) -> None:
    """No baseline: n/a. A baseline that is missing: skipped, saying how to save one."""
    plain = analyzer.analyze(record_path(_bell()), force=True)
    assert plain.coverage.checks["E2"].startswith("n/a")
    missing = _against(tmp_path / "nothing.qdrun", _bell())
    status = missing.coverage.checks["E2"]
    assert status.startswith("skipped") and "--save-baseline" in status


SCRIPT = """
from qiskit import QuantumCircuit
from qiskit.providers.basic_provider import BasicSimulator

qc = QuantumCircuit(2, 2, name="pair")
qc.h(0)
qc.cx(0, 1)
qc.measure([0, 1], [0, 1])
BasicSimulator().run(qc, shots=200, seed_simulator=1).result()
"""


def test_save_baseline_then_compare_after_an_edit(tmp_path: Path) -> None:
    """``--save-baseline`` keeps the run; after an edit, ``--baseline`` compares with it."""
    script = tmp_path / "pair.py"
    script.write_text(SCRIPT, encoding="utf-8")
    runs = tmp_path / "runs"
    saved = run_cli(["run", "--dir", str(runs), "--save-baseline", "pair.py"], cwd=tmp_path)
    assert saved.returncode == 0, saved.stderr
    assert (runs / "baselines" / "pair.qdrun").is_file() and "saved as the baseline" in saved.stderr
    script.write_text(SCRIPT.replace("qc.cx(0, 1)", "qc.cx(1, 0)"), encoding="utf-8")
    compared = run_cli(["run", "--json", "--dir", str(runs), "pair.py", "--baseline"], cwd=tmp_path)
    assert compared.returncode == 0, compared.stderr
    summary = json.loads(compared.stdout[compared.stdout.index('{\n  "run"') :])
    found = [(f["rule"], f["at"]["line"]) for f in summary["findings"]]
    assert ("E2", 7) in found


def test_analyze_compares_an_earlier_run_with_a_baseline(tmp_path: Path) -> None:
    """``qisdebug analyze RUN --baseline-run OTHER`` adds E2 to a run recorded without it."""
    baseline = record_path(_bell())
    later = record_path(_bell(swap=True))
    analyzer.analyze(later)
    result = run_cli(["analyze", str(later), "--baseline-run", str(baseline)], cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    assert any(f.rule == "E2" for f in runfile.read(later).findings)


def test_a_view_opened_by_run_keeps_the_baseline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``run --baseline --tui``: the view may analyse first, so it must get the baseline.

    Views start without QISDEBUG_* variables so they do not record; once,
    that also dropped the baseline, and E2 said n/a in the view.
    """
    monkeypatch.setenv("QISDEBUG", "1")
    monkeypatch.setenv("QISDEBUG_PID", "1")
    monkeypatch.setenv("QISDEBUG_BASELINE", "/runs/baselines/x.qdrun")
    environment = viewer.view_environment()
    assert environment["QISDEBUG_BASELINE"] == "/runs/baselines/x.qdrun"
    assert "QISDEBUG" not in environment and "QISDEBUG_PID" not in environment


def test_baseline_without_a_saved_one_stops_before_running(tmp_path: Path) -> None:
    """``--baseline`` with nothing saved says how to save one, and does not run the script.

    Running anyway left E2 skipped, which a view showed as no findings.
    """
    (tmp_path / "pair.py").write_text(SCRIPT, encoding="utf-8")
    runs = tmp_path / "runs"
    result = run_cli(["run", "--dir", str(runs), "--baseline", "pair.py"], cwd=tmp_path)
    assert result.returncode == 2
    assert (
        "no baseline saved for pair.py" in result.stderr
        and "--save-baseline pair.py" in result.stderr
    )
    assert not list(runs.glob("*.qdrun"))
