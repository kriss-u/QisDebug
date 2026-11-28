"""The analyzer: claims, the reader fallback, failure recording and the detached process."""

from __future__ import annotations

import subprocess
import sys
import textwrap
import time
from pathlib import Path

from _helpers import clean_environment, record, run_python

import qisdebug
from qisdebug.core import analyzer, runfile
from qisdebug.core.redact import Redactor


def _recorded(run_dir: Path) -> Path:
    from qiskit import QuantumCircuit
    from qiskit.providers.basic_provider import BasicSimulator

    def body() -> None:
        qc = QuantumCircuit(1, 1)
        qc.x(0)
        qc.measure(0, 0)
        BasicSimulator().run(qc, shots=10, seed_simulator=1).result()

    record(body)
    (path,) = run_dir.glob("*.qdrun")
    return path


def test_analyze_writes_findings_and_state(run_dir: Path) -> None:
    """analyze() runs every check, records coverage per rule and marks the run done."""
    path = _recorded(run_dir)
    assert qisdebug.load_run(path).manifest.analysis.state == "pending"
    run = analyzer.analyze(path)
    assert run.manifest.analysis.state == "done"
    assert set(run.coverage.checks) >= {"S1", "S3", "P1", "P3", "C1", "S7", "P2"}
    assert qisdebug.load_run(path).manifest.analysis.state == "done"
    assert not list(run_dir.glob("*.analyzing"))


def test_reader_waits_for_a_live_claim_and_takes_over_a_dead_one(run_dir: Path) -> None:
    """A claim held by a live process blocks; a claim whose process is gone is taken over."""
    path = _recorded(run_dir)
    claim = path.with_name(path.name + analyzer.CLAIM_SUFFIX)
    claim.write_text("999999999", encoding="utf-8")
    assert not analyzer.is_running(path)
    assert analyzer.ensure_analyzed(path).manifest.analysis.state == "done"
    assert not claim.exists()

    sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])  # pylint: disable=consider-using-with
    try:
        claim.write_text(str(sleeper.pid), encoding="utf-8")
        assert analyzer.is_running(path)
        assert not analyzer._try_claim(path)  # pylint: disable=protected-access
    finally:
        sleeper.kill()
        sleeper.wait()
        claim.unlink(missing_ok=True)


def test_failed_analysis_is_recorded(run_dir: Path) -> None:
    """An analysis that raises leaves state 'failed' with the error, and releases the claim."""
    path = _recorded(run_dir)
    run = runfile.read(path)
    broken = run.model_copy(
        update={"manifest": run.manifest.model_copy(update={"adapter": "no.such.adapter"})}
    )
    runfile.replace(broken, path, Redactor())
    result = analyzer.analyze(path)
    assert result.manifest.analysis.state == "failed"
    assert (
        result.manifest.analysis.error and "ModuleNotFoundError" in result.manifest.analysis.error
    )
    assert not path.with_name(path.name + analyzer.CLAIM_SUFFIX).exists()


def test_force_reanalyses(run_dir: Path) -> None:
    """analyze(force=True) runs again on a run that is already done."""
    path = _recorded(run_dir)
    first = analyzer.analyze(path).manifest.analysis.started
    time.sleep(0.01)
    assert analyzer.analyze(path).manifest.analysis.started == first
    assert analyzer.analyze(path, force=True).manifest.analysis.started != first


def test_session_end_starts_a_detached_analyzer(tmp_path: Path) -> None:
    """With QISDEBUG_ANALYZE unset, the program exits and a detached process analyses the run."""
    run_dir = tmp_path / "runs"
    code = textwrap.dedent(
        """
        import qisdebug
        from qiskit import QuantumCircuit
        from qiskit.providers.basic_provider import BasicSimulator
        qisdebug.start()
        qc = QuantumCircuit(1, 1)
        qc.measure(0, 0)
        BasicSimulator().run(qc, shots=5, seed_simulator=1).result()
        """
    )
    result = run_python(code, clean_environment(QISDEBUG_DIR=str(run_dir)))
    assert result.returncode == 0, result.stderr
    assert "analysing in background" in result.stderr
    (path,) = run_dir.glob("*.qdrun")
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline and runfile.read(path).manifest.analysis.state != "done":
        time.sleep(0.2)
    assert runfile.read(path).manifest.analysis.state == "done"
