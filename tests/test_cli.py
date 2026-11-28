"""The qisdebug command: every command in text and --json, exit codes, and colour."""

from __future__ import annotations

import io
import json
import subprocess
from pathlib import Path

import pytest
from _helpers import CORPUS, record_script, run_cli

from qisdebug import __version__
from qisdebug.cli import main as cli
from qisdebug.cli import render
from qisdebug.core import viewer
from qisdebug.core.model import SCHEMA_VERSION

P01 = CORPUS / "p01_compose_not_inplace"


@pytest.fixture(scope="module", name="p01_run")
def _p01_run(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Record p01's buggy script once."""
    return record_script("buggy.py", P01, tmp_path_factory.mktemp("cli-runs"))


def _main(capsys: pytest.CaptureFixture[str], *arguments: str) -> tuple[int, str, str]:
    code = cli.main(list(arguments))
    out, err = capsys.readouterr()
    return code, out, err


def test_version_and_no_command(capsys: pytest.CaptureFixture[str]) -> None:
    """--version prints the version; no command prints help and exits 2."""
    assert _main(capsys, "--version")[:2] == (0, f"qisdebug {__version__}\n")
    code, out, _ = _main(capsys)
    assert code == 2 and "usage: qisdebug" in out


def test_run_exit_codes(tmp_path: Path) -> None:
    """run passes the script's code through; --fail-on-findings exits 3 on a problem only."""
    runs = str(tmp_path / "runs")
    buggy = run_cli(["run", "--fail-on-findings", "--dir", runs, "buggy.py"], cwd=P01)
    assert buggy.returncode == cli.EXIT_FINDINGS, buggy.stderr
    assert "PROBLEM  S1  buggy.py:16" in buggy.stderr
    fixed = run_cli(["run", "--fail-on-findings", "--dir", runs, "fixed.py"], cwd=P01)
    assert fixed.returncode == 0, fixed.stderr
    failing = tmp_path / "fails.py"
    failing.write_text("import sys\nsys.exit(4)\n", encoding="utf-8")
    assert run_cli(["run", "--dir", runs, str(failing)], cwd=tmp_path).returncode == 4
    assert run_cli(["run"], cwd=tmp_path).returncode == 2


def test_show_text_and_json(p01_run: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """show prints the verdict; --json the summary with findings and coverage."""
    code, out, _ = _main(capsys, "show", str(p01_run))
    assert code == 0 and "1 problem(s)" in out and "PROBLEM  S1  buggy.py:16" in out
    code, out, _ = _main(capsys, "show", str(p01_run), "--json")
    summary = json.loads(out)
    assert code == 0 and summary["run_id"] == p01_run.stem
    assert [f["id"] for f in summary["findings"]] == ["S1-1"]
    assert summary["coverage"]["checks"]["S1"] == "problem"


def test_show_gui_needs_the_extra(
    p01_run: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without pywebview, show --gui exits 2 with the pip line instead of a traceback."""
    monkeypatch.setattr(viewer.importlib.util, "find_spec", lambda name: None)
    code, _, err = _main(capsys, "show", str(p01_run), "--gui")
    assert code == 2 and 'pip install "qisdebug[gui]"' in err


def test_show_gui_starts_the_window_in_a_child(
    p01_run: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """With pywebview, show --gui runs python -m qisdebug.gui RUN and returns its code."""
    calls: list[list[str]] = []

    def fake_run(
        command: list[str], env: dict[str, str], check: bool
    ) -> subprocess.CompletedProcess[str]:
        assert not check and not any(name.startswith("QISDEBUG") for name in env)
        calls.append(command)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(viewer.importlib.util, "find_spec", lambda name: object())
    monkeypatch.setattr(viewer.subprocess, "run", fake_run)
    monkeypatch.setattr(viewer, "has_display", lambda: True)
    assert _main(capsys, "show", str(p01_run), "--gui")[0] == 0
    assert _main(capsys, "show", str(p01_run), "--tui")[0] == 0
    assert [c[1:] for c in calls] == [
        ["-m", "qisdebug.gui", str(p01_run)],
        ["-m", "qisdebug.tui", str(p01_run)],
    ]


def test_viewers_say_what_is_missing(
    p01_run: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """No display: --gui points to --tui. No Textual: --tui names the tui extra."""
    monkeypatch.setattr(viewer.importlib.util, "find_spec", lambda name: object())
    monkeypatch.setattr(viewer, "has_display", lambda: False)
    code, _, err = _main(capsys, "show", str(p01_run), "--gui")
    assert code == 2 and "terminal view (tui)" in err
    monkeypatch.setattr(viewer.importlib.util, "find_spec", lambda name: None)
    code, _, err = _main(capsys, "show", str(p01_run), "--tui")
    assert code == 2 and 'pip install "qisdebug[tui]"' in err


def test_has_display(monkeypatch: pytest.MonkeyPatch) -> None:
    """Linux needs DISPLAY or WAYLAND_DISPLAY; macOS over SSH needs a forwarded one too."""
    for name in ("DISPLAY", "WAYLAND_DISPLAY", "SSH_CONNECTION", "SSH_TTY"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(viewer.sys, "platform", "linux")
    assert not viewer.has_display()
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-0")
    assert viewer.has_display()
    monkeypatch.delenv("WAYLAND_DISPLAY")
    monkeypatch.setattr(viewer.sys, "platform", "darwin")
    assert viewer.has_display()
    monkeypatch.setenv("SSH_CONNECTION", "10.0.0.1 22 10.0.0.2 22")
    assert not viewer.has_display()


def test_run_opens_a_viewer_and_checks_expectations(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """run --tui opens the view on the new run before the verdict; --expect adds the report."""
    p13 = CORPUS / "p13_iqft_missing_swaps"
    expectations = str(p13 / "expectations.json")
    opened: list[tuple[Path, str]] = []
    monkeypatch.setattr(viewer, "open_view", lambda path, kind: opened.append((path, kind)) or 0)
    monkeypatch.chdir(p13)
    runs = str(tmp_path / "runs")
    arguments = ["run", "--tui", "--expect", expectations, "--fail-on-findings", "--dir", runs]
    code, _, err = _main(capsys, *arguments, "buggy.py")
    assert code == cli.EXIT_FINDINGS
    assert len(opened) == 1 and opened[0][1] == "tui" and opened[0][0].suffix == ".qdrun"
    assert "first failing: buggy.py:27" in err
    arguments = ["run", "--json", "--expect", expectations, "--dir", runs]
    code, out, _ = _main(capsys, *arguments, "buggy.py")
    report = json.loads(out[out.index('{\n  "run"') :])["expectations"]
    assert code == 0 and report["first_failing"] == "buggy.py:27" and report["failed"] == 1


def test_view_flags_after_the_script(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """run's options work after the script, other arguments stay the script's, -- ends them."""
    script = tmp_path / "echo_args.py"
    script.write_text(
        "import sys, pathlib\npathlib.Path('argv.txt').write_text(' '.join(sys.argv[1:]))\n",
        encoding="utf-8",
    )
    opened: list[str] = []
    monkeypatch.setattr(viewer, "open_view", lambda path, kind: opened.append(kind) or 0)
    monkeypatch.chdir(tmp_path)
    runs = str(tmp_path / "runs")
    assert _main(capsys, "run", "--dir", runs, "echo_args.py", "a", "--tui", "b")[0] == 0
    assert opened == ["tui"] and (tmp_path / "argv.txt").read_text(encoding="utf-8") == "a b"
    assert _main(capsys, "run", "--dir", runs, "echo_args.py", "--gui")[0] == 0
    assert opened == ["tui", "gui"]
    assert _main(capsys, "run", "--dir", runs, "echo_args.py", "a", "--", "--tui")[0] == 0
    assert opened == ["tui", "gui"]
    assert (tmp_path / "argv.txt").read_text(encoding="utf-8") == "a --tui"
    code, _, err = _main(capsys, "run", "--gui", "--dir", runs, "echo_args.py", "--tui")
    assert code == 2 and "not both" in err
    expectations = str(CORPUS / "p13_iqft_missing_swaps" / "expectations.json")
    code, out, _ = _main(
        capsys, "run", "echo_args.py", "--shots", "5", "--json", "--dir", runs, "--d", "x"
    )
    assert code == 0 and json.loads(out[out.index('{\n  "run"') :])["run"].startswith(runs)
    assert (tmp_path / "argv.txt").read_text(encoding="utf-8") == "--shots 5 --d x"
    code, _, err = _main(capsys, "run", "--dir", runs, "echo_args.py", "--expect", expectations)
    assert code == 0 and "skipped" in err


def test_analyze_and_dump(p01_run: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """analyze --force runs the checks again; dump prints the run file as JSON."""
    code, out, _ = _main(capsys, "analyze", str(p01_run), "--force")
    assert code == 0 and "S1" in out
    code, out, _ = _main(capsys, "dump", str(p01_run))
    assert code == 0 and json.loads(out)["schema"] == SCHEMA_VERSION


def test_unknown_run_exits_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """A run that does not exist is an error message and exit 2."""
    code, _, err = _main(capsys, "show", str(tmp_path / "missing.qdrun"))
    assert code == 2 and "no run file" in err


def test_doctor_text(capsys: pytest.CaptureFixture[str]) -> None:
    """doctor lists versions, the startup hook, hook layers and the run directory."""
    code, out, _ = _main(capsys, "doctor")
    assert code == 0
    for text in ("qiskit", "pywebview", "startup hook", "hook layers:", "run directory:"):
        assert text in out


class _Terminal(io.StringIO):
    """A text stream that says it is a terminal."""

    def isatty(self) -> bool:
        """Return True, as a terminal would."""
        return True


def test_colour_only_on_a_terminal(monkeypatch: pytest.MonkeyPatch) -> None:
    """emit colours text on a terminal, and never in a pipe or with NO_COLOR."""
    pytest.importorskip("rich")
    text = "PROBLEM  S1  buggy.py:16  compose() returned a new circuit"
    plain = io.StringIO()
    render.emit(text, plain)
    assert plain.getvalue() == text + "\n"
    terminal = _Terminal()
    render.emit(text, terminal)
    assert "\x1b[" in terminal.getvalue() and "buggy.py:16" in terminal.getvalue()
    monkeypatch.setenv("NO_COLOR", "1")
    quiet = _Terminal()
    render.emit(text, quiet)
    assert quiet.getvalue() == text + "\n"
