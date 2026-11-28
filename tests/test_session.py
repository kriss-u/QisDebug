"""The single session: start/end idempotence, exit and SIGTERM handling, child processes."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

import qisdebug
from qisdebug.core import patches, session


def _child(
    code: str, run_dir: Path, env: dict[str, str] | None = None
) -> subprocess.CompletedProcess[str]:
    environment = {k: v for k, v in os.environ.items() if not k.startswith("QISDEBUG")}
    environment.update({"QISDEBUG_DIR": str(run_dir), **(env or {})})
    return subprocess.run(
        [sys.executable, "-c", textwrap.dedent(code)],
        env=environment,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )


def test_start_is_idempotent_and_end_writes_one_file(run_dir: Path) -> None:
    """A second start returns the same session; end writes exactly one run file."""
    first = qisdebug.start()
    assert qisdebug.start() is first
    assert qisdebug.recording()
    path = qisdebug.end()
    assert path is not None and path.parent == run_dir
    assert list(run_dir.glob("*.qdrun")) == [path]
    assert not qisdebug.recording()
    assert qisdebug.end() is None


def test_end_restores_every_patch() -> None:
    """After end(), Qiskit's methods are the originals again."""
    from qiskit import QuantumCircuit

    # The patched method under test.
    original = QuantumCircuit._append  # pylint: disable=protected-access
    qisdebug.start()
    # The patched method under test.
    assert QuantumCircuit._append is not original  # pylint: disable=protected-access
    qisdebug.end()
    # The patched method under test.
    assert QuantumCircuit._append is original  # pylint: disable=protected-access
    assert not patches.installed()


def test_discard_writes_nothing(run_dir: Path) -> None:
    """discard() stops recording without a run file."""
    qisdebug.start()
    session.discard()
    assert not qisdebug.recording()
    assert not list(run_dir.glob("*.qdrun"))


def test_exit_handler_writes_the_run(run_dir: Path) -> None:
    """A session never ended explicitly is written when the interpreter exits."""
    result = _child(
        """
        import qisdebug
        from qiskit import QuantumCircuit
        qisdebug.start()
        qc = QuantumCircuit(1)
        qc.h(0)
        """,
        run_dir,
    )
    assert result.returncode == 0, result.stderr
    (path,) = run_dir.glob("*.qdrun")
    assert [op.name for op in qisdebug.load_run(path).ops] == ["h"]
    assert "qisdebug: recorded ->" in result.stderr


@pytest.mark.skipif(sys.platform == "win32", reason="SIGTERM semantics differ on Windows")
def test_sigterm_writes_the_run_then_exits_with_the_signal(run_dir: Path) -> None:
    """A SIGTERM (for example an MCP timeout) still leaves the run file behind."""
    result = _child(
        """
        import os, signal, qisdebug
        from qiskit import QuantumCircuit
        qisdebug.start()
        QuantumCircuit(1).x(0)
        os.kill(os.getpid(), signal.SIGTERM)
        """,
        run_dir,
    )
    assert result.returncode == -signal.SIGTERM
    assert len(list(run_dir.glob("*.qdrun"))) == 1


@pytest.mark.skipif(sys.platform == "win32", reason="SIGTERM semantics differ on Windows")
def test_existing_sigterm_handler_is_left_alone(run_dir: Path) -> None:
    """qisdebug installs its SIGTERM handler only when the program has none."""
    result = _child(
        """
        import signal, qisdebug
        def mine(signum, frame):
            pass
        signal.signal(signal.SIGTERM, mine)
        qisdebug.start()
        print(signal.getsignal(signal.SIGTERM) is mine)
        """,
        run_dir,
    )
    assert result.stdout.strip() == "True"


def test_child_of_a_recording_process_does_not_record(run_dir: Path) -> None:
    """QISDEBUG_PID naming another process stops an inherited QISDEBUG=1 from recording."""
    result = _child(
        "from qisdebug.core import session; print(session.recording())",
        run_dir,
        {"QISDEBUG": "1", "QISDEBUG_PID": "1"},
    )
    assert result.stdout.strip() == "False"


def test_report_variable_receives_the_run_path(run_dir: Path, tmp_path: Path) -> None:
    """QISDEBUG_RUN_REPORT is how qisdebug run learns where the child wrote its run."""
    report = tmp_path / "report"
    result = _child(
        "import qisdebug; qisdebug.start(); qisdebug.end()",
        run_dir,
        {"QISDEBUG_RUN_REPORT": str(report)},
    )
    assert result.returncode == 0, result.stderr
    assert Path(report.read_text(encoding="utf-8")).parent == run_dir


@pytest.mark.usefixtures("run_dir")
def test_view_opens_the_run_when_recording_ends(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """start(view=...) or QISDEBUG_VIEW opens the run at end(); qisdebug run's child never does."""
    from qisdebug.core import viewer

    opened: list[tuple[Path, str]] = []
    monkeypatch.setattr(viewer, "open_view", lambda path, kind: opened.append((path, kind)) or 0)
    qisdebug.start(view="tui")
    first = qisdebug.end()
    monkeypatch.setenv("QISDEBUG_VIEW", "gui")
    qisdebug.start()
    second = qisdebug.end()
    monkeypatch.setenv(session.ANALYZE_VARIABLE, "parent")
    qisdebug.start(view="tui")
    qisdebug.end()
    assert opened == [(first, "tui"), (second, "gui")]

    def refuse(path: Path, kind: str) -> int:
        raise qisdebug.ExtraMissingError("tui", f"the view for {path.name} ({kind})")

    monkeypatch.setattr(viewer, "open_view", refuse)
    monkeypatch.delenv(session.ANALYZE_VARIABLE)
    qisdebug.start(view="tui")
    assert qisdebug.end() is not None
    assert 'pip install "qisdebug[tui]"' in capsys.readouterr().err
