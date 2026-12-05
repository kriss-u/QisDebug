"""WebAssembly paths in a host interpreter without child processes."""

import importlib
import json
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

import qisdebug
from qisdebug.cli.main import main
from qisdebug.core import query
from qisdebug.gui.bridge import Bridge


@pytest.fixture(name="browser_runtime")
def _browser_runtime(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[Bridge]:
    """Simulate WebAssembly and supply the browser host's window provider."""
    monkeypatch.chdir(tmp_path)
    modules = (
        "cli.main", "core.analyzer", "core.clipboard", "core.session", "core.viewer", "gui.bridge",
    )
    for name in modules:
        monkeypatch.setattr(importlib.import_module(f"qisdebug.{name}"), "is_wasm", lambda: True)
    monkeypatch.setenv("QISDEBUG_ANALYZE", "background")
    opened: list[Bridge] = []
    host = ModuleType("webview")
    host.__dict__.update(
        create_window=lambda _title, **kwargs: opened.append(kwargs["js_api"]),
        start=lambda **_kwargs: None,
    )
    monkeypatch.setitem(sys.modules, "webview", host)

    def no_processes(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("The host cannot start a subprocess")

    monkeypatch.setattr(subprocess, "Popen", no_processes)
    return opened


def test_browser_cli_opens_a_recording_and_can_rerun_in_place(
    browser_runtime: list[Bridge], capsys: pytest.CaptureFixture[str], tmp_path: Path,
) -> None:
    """The CLI, JSON output and desktop page bridge can run inside a browser host."""
    script = tmp_path / "circuit.py"
    source = (
        "import os, sys\nfrom qiskit import QuantumCircuit\n"
        "qc = QuantumCircuit(1)\nqc.h(0)\n"
        "os.environ['SCRIPT_ONLY'] = 'visible in the script'\n"
        "print('first', end=' '); print(sys.argv[1])\n"
    )
    script.write_text(source, encoding="utf-8")
    previous = (list(sys.argv), list(sys.path), sys.excepthook)
    assert main(["run", "--json", "--gui", script.name, "argument"]) == 0
    summary = json.loads(capsys.readouterr().out)
    assert summary["stdout_tail"] == ["first argument"]
    assert (sys.argv, sys.path, sys.excepthook) == previous
    assert "SCRIPT_ONLY" not in os.environ and Path.cwd() == tmp_path
    bridge, = browser_runtime
    assert bridge.overview()["can_rerun"]
    script.write_text(source.replace("qc.h(0)", "qc.x(0)"), encoding="utf-8")
    rerun = bridge.rerun()
    assert rerun["exit_code"] == 0 and rerun["path"] != summary["run"]
    assert len(query.runs()) == 2


def test_browser_error_and_direct_recording_finish_cleanly(
    browser_runtime: list[Bridge], capsys: pytest.CaptureFixture[str], tmp_path: Path,
) -> None:
    """A browser host can finalize a direct recording and preserve uncaught errors."""
    script = tmp_path / "raised.py"
    script.write_text("raise ValueError('test failure')\n", encoding="utf-8")
    assert main(["run", script.name]) == 1
    _, run = query.load(None)
    assert run.manifest.raised and run.manifest.raised.type == "ValueError"

    qisdebug.start(view="gui")
    recorded = qisdebug.end(error=RuntimeError("host error"))
    assert recorded and len(browser_runtime) == 1
    assert qisdebug.load_run(recorded).manifest.analysis.state == "done"
    assert "host error" in capsys.readouterr().err
