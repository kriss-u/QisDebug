"""The QISDEBUG startup hook, the _startup module form, and qisdebug run."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

from _helpers import latest_run, run_cli

import qisdebug

PTH = Path(__file__).resolve().parent.parent / "src" / "qisdebug.pth"
SCRIPT = textwrap.dedent(
    """
    import sys
    from qiskit import QuantumCircuit
    qc = QuantumCircuit(2, name="hooked")
    qc.h(0)
    qc.cx(0, 1)
    print("args", sys.argv[1:])
    """
)


def _environment(run_dir: Path, **extra: str) -> dict[str, str]:
    environment = {k: v for k, v in os.environ.items() if not k.startswith("QISDEBUG")}
    environment.update({"QISDEBUG_DIR": str(run_dir), **extra})
    return environment


def _via_pth(tmp_path: Path, script: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    """Run ``script`` after processing a site dir holding qisdebug.pth, as site-packages is."""
    site_dir = tmp_path / "site"
    site_dir.mkdir()
    (site_dir / "qisdebug.pth").write_text(PTH.read_text(encoding="utf-8"), encoding="utf-8")
    bootstrap = (
        f"import site, runpy; site.addsitedir({str(site_dir)!r}); "
        f"runpy.run_path({str(script)!r}, run_name='__main__')"
    )
    return subprocess.run(
        [sys.executable, "-c", bootstrap],
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )


def test_pth_line_starts_a_session_only_when_the_variable_is_set(
    tmp_path: Path, run_dir: Path
) -> None:
    """With QISDEBUG=1 the hook records the script; without it, qisdebug is never imported."""
    script = tmp_path / "script.py"
    script.write_text(SCRIPT + "print('qisdebug' in sys.modules)\n", encoding="utf-8")

    (tmp_path / "off").mkdir()
    off = _via_pth(tmp_path / "off", script, _environment(run_dir))
    assert off.returncode == 0, off.stderr
    assert off.stdout.strip().endswith("False")
    assert not run_dir.exists() or not list(run_dir.glob("*.qdrun"))

    (tmp_path / "on").mkdir()
    on = _via_pth(tmp_path / "on", script, _environment(run_dir, QISDEBUG="1"))
    assert on.returncode == 0, on.stderr
    assert "qisdebug: recording (QISDEBUG=1)" in on.stderr
    run = latest_run(run_dir)
    assert run.manifest.started_by == "env"
    assert [op.name for op in run.ops] == ["h", "cx"]


def test_startup_module_form_records_a_script(tmp_path: Path, run_dir: Path) -> None:
    """python -m qisdebug._startup script.py is the fallback when the .pth hook does not fire."""
    script = tmp_path / "script.py"
    script.write_text(SCRIPT, encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-m", "qisdebug._startup", str(script), "--flag", "value"],
        env=_environment(run_dir),
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "args ['--flag', 'value']" in result.stdout
    run = latest_run(run_dir)
    assert {op.at.file for op in run.ops if op.at} == {str(script.resolve())}


def test_qisdebug_run_passes_arguments_and_exit_code(tmp_path: Path, run_dir: Path) -> None:
    """qisdebug run records the script, forwards its arguments, and returns its exit code."""
    script = tmp_path / "script.py"
    script.write_text(SCRIPT + "raise SystemExit(7)\n", encoding="utf-8")
    result = run_cli(["run", "--dir", str(run_dir), str(script), "--token", "abc"], cwd=tmp_path)
    assert result.returncode == 7, result.stderr
    assert "args ['--token', 'abc']" in result.stdout
    run = latest_run(run_dir)
    assert run.manifest.started_by == "run"
    assert run.manifest.argv == ["--token", "[REDACTED]"]
    assert [op.name for op in run.ops] == ["h", "cx"]


def test_qisdebug_run_json_summary(tmp_path: Path, run_dir: Path) -> None:
    """--json prints a machine-readable summary naming the run file."""
    script = tmp_path / "script.py"
    script.write_text(SCRIPT, encoding="utf-8")
    result = run_cli(["run", "--json", "--dir", str(run_dir), str(script)], cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    summary = json.loads(result.stdout[result.stdout.index("{") :])
    assert summary["ops"] == 2 and summary["analysis"] == "pending"
    assert qisdebug.load_run(summary["run"]).ops[0].name == "h"


def test_doctor_reports_layers(tmp_path: Path) -> None:
    """qisdebug doctor reports every hook layer as attached on the installed Qiskit."""
    result = run_cli(["doctor", "--json"], cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    report = json.loads(result.stdout)
    assert all(report["hooks"].values()), report["hooks"]
    assert report["missing_targets"] == []
