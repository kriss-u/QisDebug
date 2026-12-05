"""Run selection and recoverable deletion in both interactive surfaces."""

from pathlib import Path
from shutil import copy2
from types import SimpleNamespace

import pytest
from _helpers import CORPUS, record_script
from test_tui import _drive, _settle
from textual.pilot import Pilot

from qisdebug.core import analyzer, query, viewer
from qisdebug.gui.bridge import Bridge
from qisdebug.tui.app import QisDebugApp
from qisdebug.tui.runs import RunsList


@pytest.fixture(autouse=True, name="system_trash")
def _system_trash(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Exercise the system trash call without putting test files in the user's Trash."""
    folder = tmp_path / "system-trash"
    folder.mkdir()
    monkeypatch.setattr(
        "send2trash.send2trash", lambda path: Path(path).replace(folder / Path(path).name),
    )
    return folder


@pytest.fixture(name="recordings")
def _recordings(tmp_path: Path) -> tuple[Path, Path, Path]:
    """Record one run and use two independently named copies in its directory."""
    first = record_script("buggy.py", CORPUS / "p01_compose_not_inplace", tmp_path / "runs")
    second = first.with_name("second.qdrun")
    third = first.with_name("third.qdrun")
    return first, Path(copy2(first, second)), Path(copy2(first, third))


def test_gui_trashes_multiple_runs_and_protects_the_open_recording(
    recordings: tuple[Path, Path, Path], system_trash: Path,
) -> None:
    """Only exact local IDs move, their contents survive, and the open run stays in place."""
    first, second, third = recordings
    bridge = Bridge(first)
    assert bridge.trash_runs([str(third)]).get("error")
    assert "current run" in bridge.trash_runs([query.run_id(first), query.run_id(second)])["error"]
    contents = {path.name: path.read_bytes() for path in (second, third)}
    reply = bridge.trash_runs([query.run_id(second), query.run_id(third)])
    assert not reply["errors"] and reply["current"] == str(first)
    recovered = system_trash.glob("*.qdrun")
    assert {path.name: path.read_bytes() for path in recovered} == contents
    assert [run["path"] for run in reply["runs"]] == [str(first)]


def test_analyzing_run_stays_in_place_when_other_marked_runs_move(
    recordings: tuple[Path, Path, Path],
) -> None:
    """A writer's claim prevents the run from being recreated after deletion."""
    first, second, third = recordings
    with analyzer.claim_if_idle(first) as claimed:
        assert claimed
        reply = Bridge(third).trash_runs([query.run_id(first), query.run_id(second)])
    assert first.exists() and not second.exists()
    assert reply["moved"] == [query.run_id(second)] and len(reply["errors"]) == 1


@pytest.mark.parametrize("platform", ["emscripten", "wasi"])
def test_webassembly_uses_recoverable_project_trash(
    platform: str, recordings: tuple[Path, Path, Path], system_trash: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Runs can be recovered locally without asking the browser for a system trash."""
    first, second, third = recordings
    monkeypatch.setattr(viewer, "sys", SimpleNamespace(platform=platform))
    bridge = Bridge(first)
    assert ".trash folder" in bridge.runs()["trash_recovery"]
    contents = {path.name: path.read_bytes() for path in (second, third)}
    assert not bridge.trash_runs([query.run_id(second), query.run_id(third)])["errors"]
    recovered = first.parent.glob(".trash/*/*.qdrun")
    assert {path.name: path.read_bytes() for path in recovered} == contents
    assert first.is_file() and not list(system_trash.iterdir())


def test_tui_marks_multiple_runs_and_asks_before_moving_them(
    recordings: tuple[Path, Path, Path],
) -> None:
    """Select all skips the open run, and Backspace moves the other marked recordings."""
    first, second, third = recordings
    app = QisDebugApp(first)

    async def steps(pilot: Pilot[None]) -> None:
        await pilot.press("3")
        listed = app.query_one(RunsList)
        listed.focus()
        listed.highlighted = listed.get_option_index(query.run_id(first))
        await pilot.press("space")
        assert not listed.marked
        assert await pilot.click("#select-all-runs")
        assert listed.marked == {query.run_id(second), query.run_id(third)}
        await pilot.press("backspace", "escape")
        assert first.exists() and second.exists() and len(listed.marked) == 2
        await pilot.press("backspace")
        cancel = app.screen.query_one("#cancel-run-trash")
        confirm = app.screen.query_one("#confirm-run-trash")
        assert app.focused is cancel and cancel.region.size == confirm.region.size
        await pilot.press("tab")
        assert app.focused is confirm
        edge = app.screen.get_style_at(confirm.region.x, confirm.region.y)
        label = app.screen.get_style_at(confirm.region.x + confirm.region.width // 2, confirm.region.y)
        assert edge.bgcolor == label.bgcolor and not label.reverse
        await pilot.press("shift+tab", "shift+tab")
        assert app.focused is confirm
        await pilot.press("enter")
        await _settle(app, pilot)
        assert app.path == first and listed.option_count == 1
        assert first.exists() and not second.exists() and not third.exists()

    _drive(app, steps)
