"""The terminal view's comparison screen: ``c`` on an E2 finding shows both circuits."""

from __future__ import annotations

from pathlib import Path

import pytest
from _helpers import CORPUS, record_script
from test_tui import _drive, _settle
from textual.pilot import Pilot
from textual.widgets import OptionList, Static

from qisdebug.core import analyzer
from qisdebug.core.config import Config
from qisdebug.tui.app import QisDebugApp
from qisdebug.tui.circuit import CircuitView
from qisdebug.tui.compare import CircuitComparePicker, ComparisonScreen
from qisdebug.tui.help import ShortcutsScreen


@pytest.fixture(name="edited")
def _edited(tmp_path: Path) -> Path:
    """Record p15's baseline and its edited version, analysed against the baseline."""
    p15 = CORPUS / "p15_baseline_regression"
    baseline = record_script("baseline.py", p15, tmp_path)
    edited = record_script("buggy.py", p15, tmp_path)
    analyzer.analyze(edited, force=True, config=Config(baseline=baseline))
    return edited


def _top(app: QisDebugApp) -> str:
    return str(app.screen.query_one("#compare-top", Static).render())


def test_c_opens_both_circuits_and_steps_them_together(edited: Path) -> None:
    """The comparison opens at the parting gate, ← moves both sides, Escape goes back."""
    app = QisDebugApp(edited)
    seen: dict[str, object] = {}

    async def steps(pilot: Pilot[None]) -> None:
        await pilot.press("c")
        await _settle(app, pilot)
        screen = app.screen
        assert isinstance(screen, ComparisonScreen) and screen.compared is not None
        footer = str(screen.query_one("#quick-actions", Static).render())
        await pilot.click("#quick-actions", offset=(footer.index("Shortcuts") + 2, 0))
        assert isinstance(app.screen, ShortcutsScreen)
        await pilot.press("escape")
        assert app.screen is screen
        seen["top"] = _top(app)
        seen["start"] = screen.uptos
        await pilot.press("left", "left")
        await _settle(app, pilot)
        seen["moved"] = screen.uptos
        seen["agree"] = _top(app)
        await pilot.press("shift+left")
        await _settle(app, pilot)
        seen["alone"] = screen.uptos
        assert screen.compared.aligned is not None
        right = screen.query_one("#after-circuit", CircuitView)
        first_gate = right.body[1].plain.index("┤ x ├") + 2
        origin = right.content_region.offset - right.region.offset
        await pilot.click(right, offset=origin + (first_gate, len(right.pinned) + 1 - right.top))
        assert screen.uptos == (screen.compared.aligned[1], 1)
        await pilot.press("escape")
        await _settle(app, pilot)
        seen["back"] = isinstance(app.screen, ComparisonScreen)

    _drive(app, steps)
    assert "baseline (" in str(seen["top"]) and "this run" in str(seen["top"])
    assert "differ: fidelity" in str(seen["top"])
    start, moved = seen["start"], seen["moved"]
    assert isinstance(start, tuple) and isinstance(moved, tuple)
    assert moved[1] == start[1] - 2 and moved[0] < start[0]
    assert "agree" in str(seen["agree"])
    assert seen["alone"] == moved
    assert seen["back"] is False


def test_c_picks_a_circuit_when_the_finding_has_no_comparison(tmp_path: Path) -> None:
    """An ordinary finding lets the user choose another circuit from the same run."""
    app = QisDebugApp(record_script("buggy.py", CORPUS / "p01_compose_not_inplace", tmp_path))

    async def steps(pilot: Pilot[None]) -> None:
        await pilot.press("c")
        picker = app.screen
        assert isinstance(picker, CircuitComparePicker)
        choices = picker.query_one(OptionList)
        choices.highlighted = 0
        peer = choices.get_option_at_index(0).id
        await pilot.press("enter")
        await _settle(app, pilot)
        screen = app.screen
        assert isinstance(screen, ComparisonScreen) and screen.compared is not None
        assert screen.compared.before.program.program.id == picker.current
        assert screen.compared.after.program.program.id == peer
        await pilot.press("escape")
        assert not isinstance(app.screen, (CircuitComparePicker, ComparisonScreen))

    _drive(app, steps)
