"""Findings parity: every corpus finding reads the same in the CLI, the GUI, the TUI and MCP.

The golden files are the corpus's own ``expected.json``: each expected
finding must appear, with the same id, rule, severity and location, in CLI
text, CLI JSON, the window's bridge, the terminal view and MCP. Coverage and
the state at a finding must match between the CLI and the window, and every
check's status must appear in the terminal view's Coverage tab.
"""

from __future__ import annotations

import asyncio
import importlib.util
import json
from collections import Counter
from pathlib import Path
from typing import Any

import pytest
from _helpers import CORPUS, run_pattern
from textual.widgets import OptionList

from qisdebug.cli import main as cli
from qisdebug.core.catalogue import info
from qisdebug.core.model import GROUP_TITLES
from qisdebug.gui.bridge import Bridge
from qisdebug.mcp import tools
from qisdebug.tui.app import QisDebugApp

PATTERNS = [
    directory
    for directory in sorted(p for p in CORPUS.iterdir() if p.is_dir())
    if json.loads((directory / "expected.json").read_text(encoding="utf-8"))
    .get("buggy", {})
    .get("expect")
]


def _expected(directory: Path) -> dict[str, Any]:
    return json.loads((directory / "expected.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module", name="recorded")
def _recorded(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Record every buggy corpus script that has expected findings."""
    runs = tmp_path_factory.mktemp("parity-runs")
    paths = {}
    for directory in PATTERNS:
        expected = _expected(directory)
        if "aer" in expected["requires"] and importlib.util.find_spec("qiskit_aer") is None:
            continue
        result = run_pattern(directory, expected["buggy"]["script"], runs / directory.name)
        assert result.returncode == 0, result.stderr
        summary = json.loads(result.stdout[result.stdout.index('{\n  "run"') :])
        paths[directory.name] = Path(summary["run"])
    return paths


def _key(finding: dict[str, Any]) -> tuple[str, str, str, str | None, int | None]:
    at = finding["at"]
    return (
        finding["id"],
        finding["rule"],
        finding["severity"],
        at["file"] if at else None,
        at["line"] if at else None,
    )


def _cli(capsys: pytest.CaptureFixture[str], *arguments: str) -> str:
    assert cli.main(list(arguments)) == 0
    return capsys.readouterr().out


def _check_finding(
    capsys: pytest.CaptureFixture[str], directory: Path, path: Path, finding: dict[str, Any]
) -> None:
    """Compare one finding's CLI JSON, GUI and MCP payloads, and its CLI text header."""
    number = finding["id"]
    cli_json = json.loads(_cli(capsys, "show", str(path), "--finding", number, "--json"))
    gui = Bridge(path).finding(number)
    workspace = tools.Workspace(root=directory, run_dir=path.parent)
    mcp = tools.get_finding(workspace, path.stem, number)
    keys = {_key(reply["finding"]) for reply in (cli_json, gui, mcp)}
    assert keys == {_key(finding)}, keys
    assert gui["state"] == cli_json["state"]
    assert cli_json["comparison"] == mcp["comparison"]
    assert (cli_json["comparison"] is not None) == (finding["rule"] in ("E2", "P5"))
    head = _cli(capsys, "show", str(path), "--finding", number).splitlines()[0]
    location = f"{finding['at']['file']}:{finding['at']['line']}" if finding["at"] else "-"
    assert head == (
        f"{number}  {finding['severity'].upper()}  {finding['rule']} "
        f"({GROUP_TITLES[finding['group']]})  {location}"
    )


def _terminal_view(path: Path) -> tuple[list[str], str]:
    """Return the terminal view's finding entries (first line each) and its Coverage text."""
    app = QisDebugApp(path)
    seen: tuple[list[str], str] = ([], "")

    async def main() -> None:
        nonlocal seen
        async with app.run_test(size=(160, 40)) as pilot:
            for _ in range(3):
                await app.workers.wait_for_complete()
                await pilot.pause(0.1)
            listed = app.query_one("#finding-list", OptionList)
            entries = [
                str(listed.get_option_at_index(i).prompt).splitlines()[0]
                for i in range(listed.option_count)
                if not listed.get_option_at_index(i).disabled
            ]
            await pilot.press("2")
            coverage = app.query_one("#coverage-list", OptionList)
            text = " ".join(
                str(coverage.get_option_at_index(i).prompt) for i in range(coverage.option_count)
            )
            seen = (entries, text)

    asyncio.run(main())
    return seen


def _triple(finding: dict[str, Any]) -> tuple[str, str, int | None]:
    return finding["rule"], finding["severity"], finding["at"]["line"] if finding["at"] else None


def _terminal_label(finding: dict[str, Any], show_file: bool) -> str:
    label = f"{finding['severity'].capitalize()}  {finding['rule']}"
    at = finding["at"]
    if at is not None:
        label += f"  Line {at['line']}"
        if show_file:
            label += f" in {Path(at['file']).name}"
    return label


@pytest.mark.parametrize("directory", PATTERNS, ids=lambda p: p.name)
def test_findings_read_the_same_everywhere(
    directory: Path, recorded: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """Each finding has the same id, rule, severity and location in all four surfaces."""
    if directory.name not in recorded:
        pytest.skip("needs qiskit-aer")
    path = recorded[directory.name]
    summary = json.loads(_cli(capsys, "show", str(path), "--json"))
    overview = Bridge(path).overview()
    assert overview["coverage"] == summary["coverage"]
    assert [_key(f) for f in overview["findings"]] == [_key(f) for f in summary["findings"]]
    for finding in summary["findings"]:
        _check_finding(capsys, directory, path, finding)
    entries, coverage = _terminal_view(path)
    expected = Counter(
        _terminal_label(f, len(overview["files"]) > 1) for f in summary["findings"]
    )
    assert Counter(entries) == expected
    for rule, status in summary["coverage"]["checks"].items():
        title = info(rule).title.replace("`", "")
        assert f"{rule:<3} {title}" in coverage and status.replace("`", "") in coverage
    golden = {
        (want["rule"], want["severity"], want["line"])
        for want in _expected(directory)["buggy"]["expect"]
    }
    assert golden <= {_triple(f) for f in summary["findings"]}
