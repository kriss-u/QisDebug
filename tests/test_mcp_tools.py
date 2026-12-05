"""The six MCP tools: findings first, bounded, inside the workspace, scrubbed, and killable."""

from __future__ import annotations

import asyncio
import json
import math
import shutil
import sys
import time
from pathlib import Path

import pytest

from qisdebug import mcp as mcp_entry
from qisdebug.core import query
from qisdebug.mcp import tools

CORPUS = Path(__file__).resolve().parent.parent / "bench" / "patterns"
FAKE_TOKEN = "ghp_" + "A1b2C3d4E5" * 4
HALF = 1 / math.sqrt(2)


@pytest.fixture(name="workspace")
def _workspace(tmp_path: Path) -> tools.Workspace:
    """A workspace holding copies of p01 and p12, with runs kept inside it."""
    root = tmp_path / "project"
    root.mkdir()
    shutil.copy(CORPUS / "p01_compose_not_inplace" / "buggy.py", root / "p01.py")
    shutil.copy(CORPUS / "p01_compose_not_inplace" / "fixed.py", root / "p01_fixed.py")
    shutil.copy(CORPUS / "p12_swapped_control" / "buggy.py", root / "p12.py")
    return tools.Workspace(root=root.resolve(), run_dir=root.resolve() / ".qisdebug" / "runs")


def _size(reply: dict[str, object]) -> int:
    return len(json.dumps(reply, separators=(",", ":")))


def test_run_returns_ranked_findings_and_output(workspace: tools.Workspace) -> None:
    """run gives the run id, verdict counts, findings with file:line and the output tail."""
    reply = tools.run(workspace, "p01.py")
    assert reply["timed_out"] is False and reply["exit_code"] == 0
    assert reply["verdict"] == {"problems": 1, "warnings": 0, "ignored": 0}
    (finding,) = reply["findings"]
    assert finding["rule"] == "S1" and finding["at"] == "p01.py:16"
    assert any("'00'" in line for line in reply["stdout_tail"])
    assert _size(reply) <= query.MAX_RESPONSE_BYTES


def test_scripts_outside_the_root_are_refused(workspace: tools.Workspace, tmp_path: Path) -> None:
    """A path that leaves the workspace is refused before anything runs."""
    outside = tmp_path / "outside.py"
    outside.write_text("print('ran')\n", encoding="utf-8")
    for script in (str(outside), "../outside.py"):
        reply = tools.run(workspace, script)
        assert "outside the workspace" in reply["error"]
    reply = tools.check_expectation(
        workspace, "x", [{"at": "p12.py:8", "equivalent_to": str(outside)}]
    )
    assert "outside the workspace" in reply["error"]


def test_output_is_scrubbed(workspace: tools.Workspace) -> None:
    """A token the script prints never reaches the reply."""
    script = workspace.root / "leaky.py"
    script.write_text(f"print('token is {FAKE_TOKEN}')\n", encoding="utf-8")
    reply = tools.run(workspace, "leaky.py")
    assert FAKE_TOKEN not in json.dumps(reply)
    assert any("[REDACTED:github-token]" in line for line in reply["stdout_tail"])


def test_timeout_stops_the_process_group(workspace: tools.Workspace) -> None:
    """A script past its timeout is stopped (SIGTERM, then SIGKILL) and reported."""
    script = workspace.root / "slow.py"
    script.write_text(
        "import time\nfrom qiskit import QuantumCircuit\nqc = QuantumCircuit(1)\n"
        "qc.x(0)\ntime.sleep(60)\n",
        encoding="utf-8",
    )
    started = time.monotonic()
    reply = tools.run(workspace, "slow.py", tools.RunRequest(timeout_s=4))
    assert reply["timed_out"] is True
    assert time.monotonic() - started < 30
    if sys.platform != "win32":
        summaries = query.runs(workspace.run_dir)
        assert len(summaries) == 1
        run = query.load(summaries[0].id, workspace.run_dir)[1]
        assert run.manifest.exit_code == 143 and [op.name for op in run.ops] == ["x"]


def test_drill_down_tools(workspace: tools.Workspace) -> None:
    """list_runs, get_finding, inspect, check_expectation and diff_runs on recorded runs."""
    buggy = tools.run(workspace, "p01.py")["run_id"]
    fixed = tools.run(workspace, "p01_fixed.py")["run_id"]
    bell = tools.run(workspace, "p12.py")["run_id"]
    listed = tools.list_runs(workspace, limit=2)["runs"]
    assert [r["run_id"] for r in listed] == [bell, fixed]

    detail = tools.get_finding(workspace, buggy, "S1-1")
    assert detail["finding"]["rule"] == "S1"
    assert any(line["marked"] for line in detail["source"]["lines"])

    view = tools.inspect(workspace, bell, "p12.py:8", top_k=100)
    assert view["chosen"]["ops"][0]["name"] == "cx"
    assert len(view["state"]["top"]) == 2
    assert (
        "only stage='built'"
        in tools.inspect(workspace, bell, "p12.py:8", stage="executed")["error"]
    )

    report = tools.check_expectation(
        workspace,
        bell,
        [
            {"at": "p12.py:7", "state": {"00": [HALF, 0], "01": [HALF, 0]}},
            {"at": "p12.py:8", "state": {"00": [HALF, 0], "11": [HALF, 0]}},
        ],
    )
    assert report["first_failing"] == "p12.py:8" and report["passed"] == 1
    assert "exactly one" in tools.check_expectation(workspace, bell, [{"at": "p12.py:8"}])["error"]

    diff = tools.diff_runs(workspace, buggy, fixed)
    assert diff["programs"][0]["at_a"] == "p01.py:17"
    assert "no run" in tools.get_finding(workspace, "missing", "S1-1")["error"]


def test_run_with_baseline_includes_the_diff(workspace: tools.Workspace) -> None:
    """run(baseline=...) compares the new run with the baseline run."""
    baseline = tools.run(workspace, "p01.py")["run_id"]
    reply = tools.run(workspace, "p01_fixed.py", tools.RunRequest(baseline=baseline))
    assert reply["baseline_diff"]["findings_only_in_a"] == ["S1 p01.py:16"]


def test_server_registers_tools(workspace: tools.Workspace) -> None:
    """The MCP server exposes the findings, replay and comparison tools."""
    pytest.importorskip("mcp")
    from qisdebug.mcp.server import build

    server = build(workspace.root)
    listed = asyncio.run(server.list_tools())
    assert sorted(tool.name for tool in listed) == [
        "check_expectation",
        "compare_circuits",
        "diff_runs",
        "get_finding",
        "inspect",
        "list_runs",
        "run",
    ]


def test_missing_extra_prints_the_install_line(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without the mcp package, qisdebug-mcp exits 2 with the pip line, not a traceback."""
    monkeypatch.setattr(mcp_entry.importlib.util, "find_spec", lambda name: None)
    assert mcp_entry.main([]) == mcp_entry.EXIT_MISSING_EXTRA
    assert 'pip install "qisdebug[mcp]"' in capsys.readouterr().err


def test_a_crashed_script_is_never_reported_clean(workspace: tools.Workspace) -> None:
    """A script that raises: script_failed, the exception and its line, and skipped_checks set.

    In 1.0.0b2 the reply had no findings and an empty skipped_checks, which
    the server's instructions treat as clean.
    """
    (workspace.root / "early.py").write_text("import qiskit_not_installed_here\n")
    reply = tools.run(workspace, "early.py")
    assert reply["exit_code"] == 1 and reply["script_failed"] is True
    assert reply["script_raised"]["type"] == "ModuleNotFoundError"
    assert reply["script_raised"]["at"]["line"] == 1
    assert (
        "the script raised ModuleNotFoundError at early.py:1" in reply["skipped_checks"]["script"]
    )
    assert reply["skipped_checks"]["S1"].startswith("n/a")
    clean = tools.run(workspace, "p01_fixed.py")
    assert clean["script_failed"] is False and "script" not in clean["skipped_checks"]


def test_check_expectation_names_the_function_and_file_hash(workspace: tools.Workspace) -> None:
    """Each point's source has its function and file hash, as get_finding's does."""
    bell = tools.run(workspace, "p12.py")["run_id"]
    report = tools.check_expectation(
        workspace, bell, [{"at": "p12.py:8", "state": {"00": [HALF, 0], "11": [HALF, 0]}}]
    )
    source = report["results"][0]["source"]
    assert source["function"] == "<module>" and source["sha256"]


def test_tool_errors_are_failed_calls_and_the_server_has_a_version(
    workspace: tools.Workspace,
) -> None:
    """An ``error`` reply reaches the client as isError; initialize names qisdebug's version."""
    pytest.importorskip("mcp")
    from mcp import Client

    from qisdebug import __version__
    from qisdebug.mcp.server import build

    async def session() -> tuple[str, bool, bool]:
        async with Client(build(workspace.root)) as client:
            missing = await client.call_tool("run", {"script": "does_not_exist.py"})
            listed = await client.call_tool("list_runs", {})
            info = client.server_info
            return (info.version if info else ""), missing.is_error, listed.is_error

    version, failed, listed = asyncio.run(session())
    assert version == __version__ and failed and not listed


def _expectations(workspace: tools.Workspace) -> str:
    """Write an expectations file for p12 (q0 is 1 half the time after its H) and return it."""
    path = workspace.root / "checks" / "p12.json"
    path.parent.mkdir()
    path.write_text(
        json.dumps({"expectations": [{"at": "../p12.py:7", "marginals": {"0": 0.5}}]}),
        encoding="utf-8",
    )
    return "checks/p12.json"


def test_run_evaluates_an_expectations_file_and_saves_a_baseline(
    workspace: tools.Workspace,
) -> None:
    """``expect`` and ``save_baseline`` do what ``qisdebug run`` does with them."""
    reply = tools.run(
        workspace,
        "p12.py",
        tools.RunRequest(expect=_expectations(workspace), save_baseline=True),
    )
    assert reply["expectations"]["passed"] == 1 and reply["expectations"]["failed"] == 0
    assert reply["baseline_saved"] is not None and Path(reply["baseline_saved"]).is_file()
    again = tools.run(workspace, "p12.py", tools.RunRequest(baseline="saved"))
    assert "error" not in again and "baseline_diff" in again


def test_check_expectation_reads_an_expectations_file(workspace: tools.Workspace) -> None:
    """``expect_file`` reads the CLI's format, with paths relative to the file."""
    run_id = tools.run(workspace, "p12.py")["run_id"]
    reply = tools.check_expectation(workspace, run_id, expect_file=_expectations(workspace))
    assert reply["passed"] == 1 and reply["failed"] == 0
    both = tools.check_expectation(
        workspace, run_id, [{"at": "p12.py:7", "marginals": {"0": 0.5}}], "checks/p12.json"
    )
    assert "exactly one" in both["error"]
    assert "exactly one" in tools.check_expectation(workspace, run_id)["error"]


def test_latest_names_the_newest_run(workspace: tools.Workspace) -> None:
    """Any run id may be ``latest``, which no redaction can mangle."""
    tools.run(workspace, "p01.py")
    newest = tools.run(workspace, "p12.py")["run_id"]
    assert tools.inspect(workspace, "latest", "p12.py:8")["chosen"] is not None
    assert tools.list_runs(workspace, 1)["runs"][0]["run_id"] == newest


def test_replies_say_which_qisdebug_and_python_answered(workspace: tools.Workspace) -> None:
    """``run`` and ``list_runs`` carry the qisdebug version and the interpreter path."""
    from qisdebug import __version__

    for reply in (tools.run(workspace, "p12.py"), tools.list_runs(workspace)):
        assert reply["qisdebug_version"] == __version__ and reply["python"]


def test_stderr_tail_holds_only_what_stdout_does_not(workspace: tools.Workspace) -> None:
    """The script's stdout and qisdebug's status lines are not repeated in ``stderr_tail``."""
    (workspace.root / "noisy_output.py").write_text(
        "import sys\nprint('to stdout')\nprint('to stderr', file=sys.stderr)\n",
        encoding="utf-8",
    )
    reply = tools.run(workspace, "noisy_output.py")
    assert "to stdout" in reply["stdout_tail"]
    assert reply["stderr_tail"] == ["to stderr"]


def test_a_glob_runs_every_matching_script(workspace: tools.Workspace) -> None:
    """``*.py`` runs each script and returns one row per script, with its findings."""
    reply = tools.run(workspace, "*.py")
    rows = {row["script"]: row for row in reply["runs"]}
    assert sorted(rows) == ["p01.py", "p01_fixed.py", "p12.py"]
    assert rows["p01.py"]["findings"] == ["S1 problem p01.py:16"]
    assert rows["p01_fixed.py"]["findings"] == []
    assert reply["scripts"] == 3 and all(row["run_id"] for row in rows.values())
    refused = tools.run(workspace, "*.py", tools.RunRequest(save_baseline=True))
    assert "single script" in refused["error"]
