"""Run selection and recoverable deletion in both interactive surfaces."""

from pathlib import Path
from shutil import copy2

import pytest
from _helpers import CORPUS, record_script
from test_tui import _drive, _settle
from textual.pilot import Pilot

from qisdebug.core import analyzer, query
from qisdebug.gui.bridge import Bridge
from qisdebug.tui.app import QisDebugApp
from qisdebug.tui.runs import RunsList


@pytest.fixture(name="recordings")
def _recordings(tmp_path: Path) -> tuple[Path, Path, Path]:
    """Record one run and use two independently named copies in its directory."""
    first = record_script("buggy.py", CORPUS / "p01_compose_not_inplace", tmp_path / "runs")
    second = first.with_name("second.qdrun")
    third = first.with_name("third.qdrun")
    return first, Path(copy2(first, second)), Path(copy2(first, third))


def test_gui_trashes_multiple_runs_and_selects_the_next_recording(
    recordings: tuple[Path, Path, Path],
) -> None:
    """Only exact local IDs move, their contents survive, and the remaining run opens."""
    first, second, third = recordings
    bridge = Bridge(first)
    assert bridge.trash_runs([str(third)]).get("error")
    contents = {path.name: path.read_bytes() for path in (first, second)}
    reply = bridge.trash_runs([query.run_id(first), query.run_id(second)])
    assert not reply["errors"] and reply["overview"]["path"] == str(third)
    recovered = first.parent.glob(".trash/*/*.qdrun")
    assert {path.name: path.read_bytes() for path in recovered} == contents
    assert [run["path"] for run in reply["runs"]] == [str(third)]
    assert bridge.trash_runs([query.run_id(third)])["empty"]


def test_analyzing_run_stays_in_place_when_other_marked_runs_move(
    recordings: tuple[Path, Path, Path],
) -> None:
    """A writer's claim prevents the run from being recreated after deletion."""
    first, second, _ = recordings
    with analyzer.claim_if_idle(first) as claimed:
        assert claimed
        reply = Bridge(first).trash_runs([query.run_id(first), query.run_id(second)])
    assert first.exists() and not second.exists()
    assert reply["moved"] == [query.run_id(second)] and len(reply["errors"]) == 1


def test_tui_marks_multiple_runs_and_asks_before_moving_them(
    recordings: tuple[Path, Path, Path],
) -> None:
    """Space marks and Backspace confirms without opening the highlighted recording."""
    first, second, third = recordings
    app = QisDebugApp(first)

    async def steps(pilot: Pilot[None]) -> None:
        await pilot.press("3")
        listed = app.query_one(RunsList)
        listed.focus()
        for path in (first, second):
            listed.highlighted = listed.get_option_index(query.run_id(path))
            await pilot.press("space")
        await pilot.press("backspace", "escape")
        assert first.exists() and second.exists() and len(listed.marked) == 2
        await pilot.press("backspace")
        assert await pilot.click("#confirm-run-trash")
        await _settle(app, pilot)
        assert app.path == third and listed.option_count == 1
        assert not first.exists() and not second.exists()

    _drive(app, steps)
