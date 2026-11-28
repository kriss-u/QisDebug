"""The six MCP tools: findings first, bounded, inside the workspace, scrubbed, and killable."""

from __future__ import annotations

import asyncio
import json
import math
import shutil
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
    assert reply["verdict"] == {"problems": 1, "warnings": 0}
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
    script.write_text("import time\ntime.sleep(60)\n", encoding="utf-8")
    started = time.monotonic()
    reply = tools.run(workspace, "slow.py", timeout_s=2)
    assert reply["timed_out"] is True
    assert time.monotonic() - started < 30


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
    assert "only stage='built'" in tools.inspect(workspace, bell, "p12.py:8", stage="executed")[
        "error"
    ]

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
    reply = tools.run(workspace, "p01_fixed.py", baseline=baseline)
    assert reply["baseline_diff"]["findings_only_in_a"] == ["S1 p01.py:16"]


def test_server_registers_six_tools(workspace: tools.Workspace) -> None:
    """The MCP server exposes exactly the six findings-first tools."""
    pytest.importorskip("mcp")
    from qisdebug.mcp.server import build

    server = build(workspace.root)
    listed = asyncio.run(server.list_tools())
    assert sorted(tool.name for tool in listed) == [
        "check_expectation",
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
