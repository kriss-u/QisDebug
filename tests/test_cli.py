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
from qisdebug.core import runfile, viewer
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


def test_interrupted_run_reports_once_and_keeps_the_recording(tmp_path: Path) -> None:
    """An interrupted child returns 130 with its JSON summary and no traceback or viewer."""
    script = tmp_path / "interrupted.py"
    script.write_text(
        "from qiskit import QuantumCircuit\nqc = QuantumCircuit(1)\nqc.h(0)\n"
        "raise KeyboardInterrupt\n", encoding="utf-8",
    )
    result = run_cli(["run", "--json", "--gui", script.name], cwd=tmp_path)
    assert result.returncode == cli.EXIT_INTERRUPTED
    assert result.stderr.count("qisdebug: Interrupted") == 1
    assert "Traceback" not in result.stderr
    summary = json.loads(result.stdout)
    assert summary["exit_code"] == cli.EXIT_INTERRUPTED and summary["ops"] == 1
    assert Path(summary["run"]).is_file()


def test_recording_reuses_only_unchanged_runs(tmp_path: Path) -> None:
    """The script still runs, and changes to code, arguments, or the trace keep a new file."""
    script = tmp_path / "experiment.py"
    script.write_text(
        "import sys\nfrom pathlib import Path\nfrom qiskit import QuantumCircuit\n"
        "import helper\n"
        "with Path('executions.txt').open('a') as handle:\n    handle.write('run\\n')\n"
        "qc = QuantumCircuit(1)\n"
        "qc.rx(float(Path('angle.txt').read_text()), 0)\n",
        encoding="utf-8",
    )
    helper = tmp_path / "helper.py"
    helper.write_text("NAME = 'first'\n", encoding="utf-8")
    angle = tmp_path / "angle.txt"
    angle.write_text("0.5", encoding="utf-8")
    directory = tmp_path / "runs"
    first = record_script(script.name, tmp_path, directory)
    assert record_script(script.name, tmp_path, directory) == first
    helper.write_text("NAME = 'second'\n", encoding="utf-8")
    edited = record_script(script.name, tmp_path, directory)
    assert edited != first
    assert record_script(script.name, tmp_path, directory, "other") != edited
    angle.write_text("0.75", encoding="utf-8")
    assert record_script(script.name, tmp_path, directory) != edited
    assert len(list(directory.glob("*.qdrun"))) == 4
    assert (tmp_path / "executions.txt").read_text(encoding="utf-8").count("run") == 5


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
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("TERM", "xterm")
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


PRINTING = """
from qiskit import QuantumCircuit
from qiskit.providers.basic_provider import BasicSimulator

qc = QuantumCircuit(1, 1)
qc.h(0)
qc.measure(0, 0)
print("the script's own output")
print(BasicSimulator().run(qc, shots=10, seed_simulator=1).result().get_counts())
"""

CRASHING = """
from qiskit import QuantumCircuit
from qiskit.primitives import StatevectorSampler

qc = QuantumCircuit(2, 1)
qc.h(0)
qc.measure(0, 0)
qc.cx(0, 1)
qc.measure(1, 0)
qc.h(0)
StatevectorSampler().run([qc], shots=10).result()
"""


def test_run_json_prints_only_json_on_stdout(tmp_path: Path) -> None:
    """With --json the script's prints go to stderr, so stdout parses as one JSON document."""
    (tmp_path / "printing.py").write_text(PRINTING, encoding="utf-8")
    result = run_cli(["run", "--json", "printing.py"], cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    summary = json.loads(result.stdout)
    assert summary["exit_code"] == 0 and summary["raised"] is None
    assert "the script's own output" in result.stderr
    assert "the script's own output" in summary["stdout_tail"]


def test_a_script_that_raises_says_so_and_still_checks_its_circuits(tmp_path: Path) -> None:
    """The headline names the exception and the user's line; S3 still reads the circuit."""
    (tmp_path / "crashing.py").write_text(CRASHING, encoding="utf-8")
    text = run_cli(["run", "crashing.py"], cwd=tmp_path)
    assert text.returncode == 1
    assert "the script raised QiskitError at crashing.py:11" in text.stderr
    assert "S3" in text.stderr
    summary = json.loads(run_cli(["run", "--json", "crashing.py"], cwd=tmp_path).stdout)
    assert summary["raised"]["type"] == "QiskitError" and summary["raised"]["at"]["line"] == 11


def test_the_run_file_keeps_the_scripts_exit_code(tmp_path: Path) -> None:
    """The exit code is in the run file, so ``show --json`` reports it later, not ``null``."""
    (tmp_path / "crashing.py").write_text(CRASHING, encoding="utf-8")
    summary = json.loads(run_cli(["run", "--json", "crashing.py"], cwd=tmp_path).stdout)
    assert runfile.read(Path(summary["run"])).manifest.exit_code == 1
    shown = json.loads(run_cli(["show", summary["run"], "--json"], cwd=tmp_path).stdout)
    assert shown["exit_code"] == 1


def test_nothing_checked_lists_each_reason(tmp_path: Path) -> None:
    """ "nothing could be checked" is followed by each check's reason, not by nothing."""
    (tmp_path / "early.py").write_text("raise RuntimeError('before any circuit')\n")
    result = run_cli(["run", "early.py"], cwd=tmp_path)
    assert "nothing could be checked" in result.stderr
    assert "the script raised RuntimeError at early.py:1" in result.stderr
    assert "n/a      S1" in result.stderr and "n/a      P1" in result.stderr


def test_show_finding_takes_the_rule_the_table_prints(
    capsys: pytest.CaptureFixture[str], p01_run: Path
) -> None:
    """``--finding S1`` works when the run has one S1 finding (the table prints ``S1``)."""
    code, out, _ = _main(capsys, "show", str(p01_run), "--finding", "S1")
    assert code == 0 and out.startswith("S1-1  PROBLEM  S1")


def test_show_finding_with_several_of_one_rule_lists_their_ids(tmp_path: Path) -> None:
    """With two S1 findings, the rule alone is ambiguous: the error lists both ids."""
    script = tmp_path / "two.py"
    script.write_text(
        "from qiskit import QuantumCircuit\n"
        "a = QuantumCircuit(1)\nb = QuantumCircuit(1)\nb.h(0)\n"
        "a.compose(b)\na.compose(b)\n",
        encoding="utf-8",
    )
    path = record_script("two.py", tmp_path, tmp_path / "runs")
    result = run_cli(["show", str(path), "--finding", "S1"], cwd=tmp_path)
    assert result.returncode == 2 and "2 findings of S1; give one id: S1-1, S1-2" in result.stderr


def test_check_exits_3_when_an_expectation_fails(tmp_path: Path, p01_run: Path) -> None:
    """A failing expectation makes ``qisdebug check`` exit 3, like ``--fail-on-findings``."""
    view = viewer.overview(p01_run)
    finding = view.findings[0]
    assert finding.at is not None
    at = f"{finding.at.file}:{finding.at.line}"
    failing = tmp_path / "failing.json"
    failing.write_text(json.dumps({"expectations": [{"at": at, "state": {"11": 1.0}}]}))
    result = run_cli(["check", "--expect", str(failing), str(p01_run)], cwd=tmp_path)
    assert result.returncode == cli.EXIT_FINDINGS and "1 failed" in result.stdout


def test_the_version_is_in_pep_440_form() -> None:
    """``__version__`` is canonical PEP 440 (``1.0.0b2``) and is the installed metadata's.

    1.0.0b3 shipped ``1.0.0-beta.3b2``: semantic-release stamped its semver
    over a PEP 440 string. The version is now read from the metadata.
    """
    from importlib import metadata

    from packaging.version import Version

    assert str(Version(__version__)) == __version__
    assert __version__ == metadata.version("qisdebug")


def test_the_release_build_writes_pep_440_versions() -> None:
    """The release step turns semantic-release's ``1.0.0-beta.2`` into ``1.0.0b2``."""
    import runpy

    script = Path(__file__).resolve().parent.parent / ".github" / "scripts" / "pep440_version.py"
    pep440 = runpy.run_path(str(script))["pep440"]
    assert pep440("1.0.0-beta.2") == "1.0.0b2"
    assert pep440("1.1.0-rc.1") == "1.1.0rc1"
    assert pep440("1.0.0") == "1.0.0"


COPIED_THEN_CRASHED = """
from qiskit import QuantumCircuit
qc = QuantumCircuit(1, 1)
qc.h(0)
spare = qc.copy()
raise RuntimeError("stopped")
"""

DROPPED_THEN_CRASHED = """
from qiskit import QuantumCircuit
qc = QuantumCircuit(1, 1)
qc.h(0)
qc.inverse()
qc.measure(0, 0)
raise RuntimeError("stopped")
"""


def test_s1_waits_for_a_crashed_script_to_move_past_the_result(tmp_path: Path) -> None:
    """A copy the script raised before using is not S1; a dropped inverse it moved past is."""
    found = {}
    for name, script in (("copied.py", COPIED_THEN_CRASHED), ("dropped.py", DROPPED_THEN_CRASHED)):
        (tmp_path / name).write_text(script, encoding="utf-8")
        summary = json.loads(run_cli(["run", "--json", name], cwd=tmp_path).stdout)
        found[name] = {f["rule"] for f in summary["findings"]}
    assert "S1" not in found["copied.py"]
    assert "S1" in found["dropped.py"]
