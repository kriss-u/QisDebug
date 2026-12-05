"""The terminal view: stepping, the text circuit, and the app driven headlessly with Textual.

Textual's ``run_test`` runs the real app without a terminal, so unlike the
window's test this one needs no display and runs everywhere.
"""

from __future__ import annotations

import ast
import asyncio
import io
import re
import shutil
from collections.abc import Awaitable, Callable
from datetime import datetime
from pathlib import Path

import pytest
from _helpers import CORPUS, record_script, unanalysed_copy
from rich.console import Console
from textual.geometry import Region
from textual.pilot import Pilot
from textual.widgets import OptionList, Static, TabbedContent, Tabs
from textual.worker import WorkerCancelled

from qisdebug import tui
from qisdebug.core import drawings, query, viewer
from qisdebug.core.model import Program, Register
from qisdebug.core.query import Amplitude, OpGroup, OpView, ProgramView, StateView
from qisdebug.gui.bridge import Bridge
from qisdebug.tui import app as app_module
from qisdebug.tui import cursor, diagram, panes, views
from qisdebug.tui import source as source_module
from qisdebug.tui.app import QisDebugApp
from qisdebug.tui.appearance import DARK_THEME, LIGHT_THEME, ColorModeScreen
from qisdebug.tui.circuit import CircuitView
from qisdebug.tui.help import ShortcutsScreen
from qisdebug.tui.source import SourceView

Steps = Callable[[Pilot[None]], Awaitable[None]]

P01 = CORPUS / "p01_compose_not_inplace"


def _op(index: int, name: str, qubits: list[int], at: str, **extra: object) -> OpView:
    fields = {"index": index, "name": name, "qubits": qubits, "at": at, **extra}
    return OpView.model_validate(fields)


def _view(ops: list[OpView], groups: list[OpGroup], qubits: int = 3) -> ProgramView:
    program = Program(id="p", name="demo", num_qubits=qubits, num_clbits=0)
    return ProgramView(program=program, ops=ops, layers=[], groups=groups, depth=0, executed=False)


OPS = [
    _op(0, "h", [0], "a.py:3"),
    _op(1, "h", [1], "a.py:3"),
    _op(2, "cx", [0, 2], "a.py:4"),
    _op(3, "h", [1], "a.py:5"),
    _op(4, "measure", [0], "a.py:9", clbits=[0]),
]
GROUPS = [
    OpGroup(function="prepare", op_start=0, op_end=1),
    OpGroup(function="entangle", op_start=2, op_end=3),
    OpGroup(function="<module>", op_start=4, op_end=4),
]


def test_stepping_matches_the_window() -> None:
    """← → step instructions and [ ] functions within the circuit, kept within its bounds."""
    assert cursor.step_function(GROUPS, 0, 1) == 2
    assert cursor.step_function(GROUPS, 2, 1) == 4
    assert cursor.step_function(GROUPS, 4, -1) == 2
    assert cursor.step_function(GROUPS, 5, 1) == 5
    view = _view(OPS, GROUPS)
    assert cursor.moved(view, 5, "next") == 5
    assert cursor.moved(view, 0, "previous") == 0
    assert cursor.moved(view, 3, "last") == 5
    assert cursor.split_at("dir/a.py:12") == ("dir/a.py", 12)
    assert cursor.split_at(None) is None


def test_times_read_in_words() -> None:
    """Runs are named by when they started, relative to today, and by how long ago."""
    noon = datetime(2026, 11, 28, 12, 0, 0).timestamp()
    assert viewer.when_text(noon - 3600, noon) == "Today 11:00:00 AM"
    assert viewer.when_text(noon + 3600 * 1.5, noon) == "Today 1:30:00 PM"
    assert viewer.when_text(noon - 86400, noon) == "Yesterday 12:00 PM"
    assert viewer.when_text(datetime(2026, 3, 2, 9, 5).timestamp(), noon) == "Mar 2, 9:05 AM"
    assert viewer.when_text(datetime(2025, 3, 2, 0, 5).timestamp(), noon) == "Mar 2 2025, 12:05 AM"
    assert [viewer.ago_text(noon - gone, noon) for gone in (10, 300, 7200, 172800)] == [
        "just now",
        "5 min ago",
        "2 h ago",
        "2 days ago",
    ]


def test_cells_draw_controls_targets_and_measurements() -> None:
    """Controls are round dots, and angles are shown as multiples of π."""
    assert diagram.cells(_op(0, "cx", [0, 2], "")) == {0: "●", 2: "X"}
    assert diagram.cells(_op(0, "ccx", [0, 1, 2], "")) == {0: "●", 1: "●", 2: "X"}
    assert diagram.cells(_op(0, "crz", [1, 0], "", params=[1.5707963267948966])) == {
        1: "●",
        0: "rz(π/2)",
    }
    assert diagram.cells(_op(0, "measure", [2], "", clbits=[1])) == {2: "M1"}
    assert diagram.cells(_op(0, "ry", [0], "", params=[1.1])) == {0: "ry(1.1)"}
    assert diagram.cells(_op(0, "barrier", [0, 1], "")) == {0: "░", 1: "░"}


def test_layout_packs_within_groups_and_folds() -> None:
    """Ops share a column only when their rows don't overlap, and never across groups."""
    columns = diagram.layout(_view(OPS, GROUPS))
    assert [c.ops for c in columns] == [[0, 1], [2], [3], [4]]
    folded = diagram.layout(_view(OPS, GROUPS), {1})
    expected = [([0, 1], None), ([2, 3], "entangle"), ([4], None)]
    assert [(c.ops, c.folded) for c in folded] == expected


def test_arrows_move_between_visible_circuit_items(tmp_path: Path) -> None:
    """Each folded function is one step, even if folded partway through."""
    run = record_script("buggy.py", CORPUS / "p21_ancilla_not_uncomputed", tmp_path / "runs")
    app = QisDebugApp(run)

    async def steps(pilot: Pilot[None]) -> None:
        await pilot.press("home", "right", "right", "right", "f")
        assert app.shown.cursor and app.shown.cursor.upto == 3
        assert app.shown.folded[app.shown.cursor.program] == {1}
        await pilot.press("right")
        assert app.shown.cursor.upto == 5
        await pilot.press("f")
        assert app.shown.cursor.upto == 5
        for key, expected in (
            ("left", 4), ("right", 13), ("right", 14), ("left", 13),
            ("left", 4), ("left", 2), ("left", 1), ("right", 2), ("right", 4),
        ):
            await pilot.press(key)
            assert app.shown.cursor.upto == expected
        await pilot.press("f", "left")
        assert app.shown.cursor.upto == 3
        await pilot.press("F")
        assert app.shown.cursor.upto == 3
        assert app.shown.folded[app.shown.cursor.program] == {0, 1, 2, 3}
        await pilot.press("right", "shift+f")
        assert app.shown.cursor.upto == 13
        assert not app.shown.folded[app.shown.cursor.program]
        await pilot.resize_terminal(74, 34)
        fold_all = _text(app, "#quick-actions").index("[F] Fold/unfold all")
        for expected in ({0, 1, 2, 3}, set()):
            await pilot.click("#quick-actions", offset=(fold_all + 1, 0))
            assert app.shown.folded[app.shown.cursor.program] == expected

    _drive(app, steps)


def test_draw_keeps_the_cursor_in_view() -> None:
    """A narrow drawing still holds the cursor's column, marked with ▼, and says what is hidden."""
    many = [_op(i, "h", [i % 3], "a.py:1") for i in range(60)]
    rows = diagram.draw(_view(many, [OpGroup(function="f", op_start=0, op_end=59)]), 30, 40)
    assert len(rows) == 2 + 3 * 3
    assert "▼" in rows[1].plain
    assert "more" in rows[0].plain and "before" in rows[0].plain


def test_a_scrolled_window_keeps_the_qubit_names_on_the_left() -> None:
    """Scrolling sideways starts the window at another column; every qubit row keeps its name."""
    many = [_op(i, "h", [i % 3], "a.py:1") for i in range(60)]
    view = _view(many, [OpGroup(function="f", op_start=0, op_end=59)])
    around = diagram.draw_window(view, 60, 40)
    scrolled = diagram.draw_window(view, 60, 40, diagram.Options(first=3))
    assert around.start > 3 and scrolled.start == 3 and scrolled.total == around.total
    assert [row.plain.split()[0] for row in scrolled.rows[3::3]] == ["q0", "q1", "q2"]
    assert "▼" not in scrolled.rows[1].plain


def test_named_circuit_draws_classical_registers_and_local_measurement_indices() -> None:
    """The flat destination is drawn on its named bus with the register-local index."""
    measured = [_op(i, "measure", [i], "", clbits=[bit]) for i, bit in enumerate((2, 0, 4))]
    view = _view(measured, [])
    view.program.num_clbits = 5
    view.program.qregs = [Register(name="search", bits=[0, 1]), Register(name="flag", bits=[2])]
    view.program.cregs = [
        Register(name="result", bits=[0, 1, 2]), Register(name="other", bits=[3, 4])
    ]
    rows = [row.plain for row in diagram.draw(view, 3, 100)]
    names = ["search₀", "search₁", "flag₀", "result", "other"]
    assert [row.split()[0] for row in rows[3::3]] == names
    assert rows[12].count("╩") == 2 and rows[15].count("╩") == 1
    assert [cell for cell in rows[13].split() if cell.isdigit()] == ["2", "0"]
    assert rows[16].split() == ["1"]
    assert all("═" in rows[i] for i in (12, 15))


def test_wide_state_abbreviates_basis_labels_and_preserves_copy() -> None:
    """Narrow panes show both ends of basis kets alongside probabilities and phases."""
    bits = "1110" + "01" * 14 + "0001"
    measured = StateView(
        program="p", upto_op=1, num_qubits=len(bits),
        top=[Amplitude(basis=bits, magnitude=1, phase=0, probability=1)],
    )
    program = Program(id="p", num_qubits=len(bits), num_clbits=0, qregs=[
        Register(name="search", bits=list(range(18))),
        Register(name="flag", bits=list(range(18, len(bits)))),
    ])
    for width in (24, 46, 65):
        output = io.StringIO()
        Console(width=width, file=output).print(views.state(measured, program))
        lines = output.getvalue().splitlines()
        assert "flag₁₇" in lines[0] and "search₀" in lines[0] and "…" in lines[0]
        assert re.search(r"\|11[01]*…[01]*01⟩", output.getvalue())
        assert "1.000" in output.getvalue() and "∠ 0" in output.getvalue()
        assert ("Pr / amplitude" if width == 24 else "probability") in output.getvalue()
    assert f"|{bits}⟩" in views.state_text(measured, program)


@pytest.fixture(scope="module", name="runs")
def _runs(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Record p01 buggy and fixed into one directory."""
    directory = tmp_path_factory.mktemp("tui-runs")
    return {
        "buggy": record_script("buggy.py", P01, directory),
        "fixed": record_script("fixed.py", P01, directory),
    }


def app_program(run_path: Path) -> str:
    """Return the id of the executed circuit in ``run_path``."""
    run = query.load(run_path)[1]
    return next(p.id for p in run.programs if query.program(run, p.id).executed)


def _drive(app: QisDebugApp, steps: Steps) -> None:
    """Run ``app`` headlessly, wait for it to settle, then run ``steps`` with its pilot."""

    async def main() -> None:
        async with app.run_test(size=(160, 40)) as pilot:
            await _settle(app, pilot)
            await steps(pilot)

    asyncio.run(main())


async def _settle(app: QisDebugApp, pilot: Pilot[None]) -> None:
    """Wait until every worker has finished and the screen has caught up.

    An exclusive worker cancelled by a newer one of its group (the analysis
    finishing while the runs list or a state is still being read) is not a
    failure: the newer one is waited for on the next pass.
    """
    for _ in range(3):
        try:
            await app.workers.wait_for_complete()
        except WorkerCancelled:
            pass
        await pilot.pause(0.1)


def _text(app: QisDebugApp, selector: str) -> str:
    return str(app.query_one(selector, Static).render())


def _circuit(app: QisDebugApp) -> str:
    """Return every row the circuit pane holds, scrolled into view or not."""
    pane = app.query_one("#circuit", CircuitView)
    return "\n".join(row.plain for row in pane.pinned + pane.body)


def _options(widget: OptionList) -> list[str]:
    return [str(widget.get_option_at_index(i).prompt) for i in range(widget.option_count)]


def test_color_mode_is_shared_with_window(
    runs: dict[str, Path], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The picker shares the GUI choice and repaints the source and drawing."""
    monkeypatch.delenv("NO_COLOR", raising=False)
    home = tmp_path / ".qisdebug"
    directory = home / "runs"
    directory.mkdir(parents=True)
    path = directory / runs["buggy"].name
    shutil.copy(runs["buggy"], path)
    bridge = Bridge(path)
    assert bridge.color_mode()["mode"] == "system"
    assert bridge.color_mode("dark", revision=2) == {"mode": "dark"}
    bridge.color_mode("light", revision=1)
    app = QisDebugApp(path)

    async def steps(pilot: Pilot[None]) -> None:
        assert app.screen.styles.background.hex.lower() == DARK_THEME.background
        status = _text(app, "#status")
        source = app.query_one("#source", SourceView)
        circuit = app.query_one("#circuit", CircuitView)
        code_column = source_module.GUTTER
        dark_background = source.get_style_at(code_column, 0).bgcolor
        await pilot.press("t")
        assert isinstance(app.screen, ColorModeScreen)
        listed = app.screen.query_one(OptionList)
        assert _options(listed) == ["System", "Light", "Dark"]
        assert listed.highlighted == 2
        await pilot.press("up", "enter")
        await pilot.pause()
        assert app.screen.styles.background.hex.lower() == LIGHT_THEME.background
        assert app.query_one("#toolbar").styles.background.hex.lower() == LIGHT_THEME.panel
        assert app.query_one("#finding-list").styles.background.hex.lower() == LIGHT_THEME.surface
        light_code = source.get_style_at(code_column, 0)
        assert light_code.bgcolor == source.rich_style.bgcolor
        assert light_code.bgcolor != dark_background
        assert light_code.color is not None and light_code.color != light_code.bgcolor
        assert source.get_style_at(code_column, 25).bgcolor == light_code.bgcolor
        assert source.get_style_at(code_column, 15).bgcolor in {
            source_module.LIGHT_LINES["problem"].bgcolor,
            source_module.LIGHT_LINES["cursor"].bgcolor,
        }
        assert circuit.get_style_at(1, 0).bgcolor == circuit.rich_style.bgcolor
        assert _text(app, "#status") == status
        assert bridge.color_mode()["mode"] == "light"
        await pilot.press("t", "up", "escape")
        assert app.theme == LIGHT_THEME.name
        await pilot.press("t", "up", "enter")
        assert app.theme in {"ansi-dark", "textual-ansi"}

    _drive(app, steps)
    assert (home / "color-mode").read_text(encoding="utf-8").strip() == "system"
    assert bridge.color_mode()["mode"] == "system"


def test_opens_on_the_finding_and_steps(runs: dict[str, Path]) -> None:
    """The p01 run opens on S1 with its line marked; the keys move the cursor like the window's."""
    app = QisDebugApp(runs["buggy"])
    seen: dict[str, str] = {}

    async def steps(pilot: Pilot[None]) -> None:
        seen["top"] = _text(app, "#top")
        seen["findings"] = " ".join(_options(app.query_one("#finding-list", OptionList)))
        source = app.query_one("#source", SourceView)
        seen["finding_line"] = str(source.marks.selected)
        seen["severities"] = repr(source.marks.findings)
        await pilot.press("home")
        await _settle(app, pilot)
        lines = []
        for _ in range(5):
            await pilot.press("down")
            await _settle(app, pilot)
            lines.append(str(source.marks.cursor))
            if source.marks.cursor == 16:
                seen["down"] = _text(app, "#status")
        seen["lines"] = " ".join(lines)
        for key, name in (("home", "home"), ("right", "right"), ("end", "end")):
            await pilot.press(key)
            await _settle(app, pilot)
            seen[name] = _text(app, "#status")
        seen["state"] = views.state_text(app.shown.state) if app.shown.state else ""
        seen["circuit"] = _circuit(app)

    _drive(app, steps)
    assert "1 problem" in seen["top"] and "warnings" not in seen["top"]
    assert "Problem  S1  Line 16" in seen["findings"]
    assert seen["finding_line"] == "16"
    assert seen["severities"] == "{16: 'problem'}"
    assert "After 0 of 2 instructions" in seen["home"]
    assert seen["lines"] == "10 11 16 17 17"
    assert "line 16" in seen["down"]
    assert "After 1 of 2 instructions" in seen["right"]
    stops = query.program(query.load(runs["buggy"])[1], app_program(runs["buggy"])).stops
    assert [(s.finding, s.at, s.upto) for s in stops] == [("S1-1", "buggy.py:16", 0)]
    assert "After 2 of 2 instructions" in seen["end"]
    assert "Recorded outcomes after instruction 2" in seen["state"]
    assert seen["circuit"].count("╩") == 2 and "c /2" in seen["circuit"]


def test_shortcuts_popup_opens_with_the_button_or_key(runs: dict[str, Path]) -> None:
    """The help control opens the shortcut list without displacing the circuit cursor."""
    app = QisDebugApp(runs["buggy"])

    async def steps(pilot: Pilot[None]) -> None:
        before = app.shown.cursor
        footer = _text(app, "#quick-actions")
        actions = (
            "Next control", "[<>-=] Resize", "[f] Fold/unfold", "[F] Fold/unfold all",
            "Rerun", "Color mode", "[q] Quit", "Commands", "Shortcuts",
        )
        positions = [footer.index(action) for action in actions]
        assert positions == sorted(positions)
        assert "Runs" not in footer
        assert "Shortcuts" not in _text(app, "#top")
        right = app.query_one("#right")
        before_resize = right.region.width
        await pilot.click("#quick-actions", offset=(footer.index("=") + 1, 0))
        assert right.region.width == before_resize + 4
        await pilot.click("#quick-actions", offset=(footer.index("Shortcuts") + 2, 0))
        assert isinstance(app.screen, ShortcutsScreen)
        await pilot.press("escape")
        assert not isinstance(app.screen, ShortcutsScreen)
        await pilot.press("question_mark")
        assert isinstance(app.screen, ShortcutsScreen)
        await pilot.press("enter")
        assert not isinstance(app.screen, ShortcutsScreen)
        await pilot.press("question_mark")
        await pilot.click("#shortcuts-close")
        assert not isinstance(app.screen, ShortcutsScreen) and app.shown.cursor == before

    _drive(app, steps)


def test_keys_from_the_command_palette_dismisses_with_escape(runs: dict[str, Path]) -> None:
    """The palette's Keys command uses the same popup as the status bar."""
    app = QisDebugApp(runs["buggy"])

    async def steps(pilot: Pilot[None]) -> None:
        before = app.screen
        await pilot.press("ctrl+p", "k", "e", "y", "s")
        await pilot.pause(0.2)
        await pilot.press("enter")
        assert isinstance(app.screen, ShortcutsScreen)
        await pilot.press("escape")
        assert app.screen is before

    _drive(app, steps)


def test_source_edits_offer_rerun_in_both_interfaces(tmp_path: Path) -> None:
    """Editing the script prompts a rerun and the prompt clears after recording the edit."""
    script = tmp_path / "experiment.py"
    source = "from qiskit import QuantumCircuit\nqc = QuantumCircuit(1)\nqc.h(0)\n"
    script.write_text(source, encoding="utf-8")
    run = record_script(script.name, tmp_path, tmp_path / "runs")
    app = QisDebugApp(run)

    async def steps(pilot: Pilot[None]) -> None:
        assert Bridge(run).watch_runs()["source_changed"] is False
        script.write_text(source.replace("qc.h", "qc.x"), encoding="utf-8")
        assert Bridge(run).watch_runs()["source_changed"] is True
        app._poll_runs()  # pylint: disable=protected-access
        await _settle(app, pilot)
        assert "Source changed since this run." in _text(app, "#banner")
        banner = _text(app, "#banner")
        await pilot.click("#banner", offset=(banner.index("Rerun script") + 2, 0))
        await _settle(app, pilot)
        assert app.path != run and "Source changed" not in _text(app, "#banner")
        assert Bridge(app.path).watch_runs()["source_changed"] is False

    _drive(app, steps)


def test_runs_tab_compares_and_opens(runs: dict[str, Path]) -> None:
    """In the runs tab, c compares the highlighted run and Enter opens it."""
    app = QisDebugApp(runs["buggy"])

    async def steps(pilot: Pilot[None]) -> None:
        await pilot.press("3")
        listed = app.query_one("#run-list", OptionList)
        current = [row.split()[2] for row in _options(listed) if "Currently open" in row]
        assert current == ["buggy.py"]
        listed.focus()
        listed.highlighted = listed.get_option_index(query.run_id(runs["fixed"]))
        await pilot.press("c")
        await _settle(app, pilot)
        assert "Finding gone: S1 buggy.py:16" in _text(app, "#comparison")
        await pilot.press("enter")
        await _settle(app, pilot)
        current = [row.split()[2] for row in _options(listed) if "Currently open" in row]
        assert current == ["fixed.py"]
        top = _text(app, "#top")
        assert "fixed.py" in top and "No findings" in top

    _drive(app, steps)


def test_opens_before_analysis_and_fills_in(runs: dict[str, Path], tmp_path: Path) -> None:
    """A run nobody has analysed opens at once, then shows its findings when the checks finish."""
    fresh = unanalysed_copy(runs["buggy"], tmp_path / runs["buggy"].name)
    assert viewer.overview(fresh).analysing
    first = views.header(viewer.overview(fresh)).plain
    app = QisDebugApp(fresh)
    seen: dict[str, str] = {}

    async def steps(_pilot: Pilot[None]) -> None:
        seen["top"] = _text(app, "#top")

    _drive(app, steps)
    assert "analysing" in first
    assert "1 problem" in seen["top"]


def test_rerun_switches_to_the_new_run(runs: dict[str, Path], tmp_path: Path) -> None:
    """r reruns the script through core.viewer and opens the run file it wrote."""
    directory = tmp_path / "runs"
    directory.mkdir()
    original = directory / runs["buggy"].name
    shutil.copy(runs["buggy"], original)
    newer = directory / "2099-01-01T00-00-00-000-buggy.qdrun"

    def runner(command: list[str], cwd: Path) -> int:
        assert command[1:4] == ["-m", "qisdebug.cli", "run"] and cwd == P01
        shutil.copy(runs["fixed"], newer)
        return 0

    app = QisDebugApp(original, runner)

    async def steps(pilot: Pilot[None]) -> None:
        await pilot.press("r")
        await _settle(app, pilot)

    _drive(app, steps)
    assert app.path == newer


def test_panes_resize_by_key_and_drag_and_reset(runs: dict[str, Path]) -> None:
    """< > and - = resize the side panes, + works too, and 0 resets the layout."""
    app = QisDebugApp(runs["buggy"])
    seen: dict[str, tuple[int, int]] = {}

    def widths() -> tuple[int, int]:
        return app.query_one("#left").region.width, app.query_one("#right").region.width

    async def steps(pilot: Pilot[None]) -> None:
        seen["start"] = widths()
        await pilot.press("greater_than_sign", "greater_than_sign", "minus", "equals_sign", "plus")
        await _settle(app, pilot)
        seen["keys"] = widths()
        divider = app.query(panes.Divider).first()
        await pilot.mouse_down(divider)
        await pilot.hover(divider, offset=(-10, 0))
        await pilot.mouse_up(divider, offset=(-10, 0))
        await _settle(app, pilot)
        seen["dragged"] = widths()
        await pilot.press("0")
        await _settle(app, pilot)
        seen["reset"] = widths()

    _drive(app, steps)
    start, keys = seen["start"], seen["keys"]
    assert keys == (start[0] + 8, start[1] + 4)
    assert seen["dragged"][0] < keys[0]
    assert seen["reset"] == start


def test_pane_sizes_stay_within_limits() -> None:
    """No drag or key makes a pane narrower than the minimum or crowds out the others."""
    pane = Region(0, 0, 50, 30)
    assert panes.width_left_of(pane, 160, 2) == panes.MIN_WIDTH
    assert panes.width_left_of(pane, 160, 150) == 160 - 2 * panes.MIN_WIDTH
    assert panes.width_right_of(Region(100, 0, 60, 30), 160, 120) == 39
    assert panes.height_above(Region(0, 10, 50, 5), 30, 11) == panes.MIN_HEIGHT
    assert panes.nudged(30, -20, 160) == panes.MIN_WIDTH


def test_clicking_a_pane_leaves_the_arrows_on_the_cursor(runs: dict[str, Path]) -> None:
    """Clicking the source or details leaves the arrow keys on the debugger cursor."""
    app = QisDebugApp(runs["buggy"])
    steps_seen: list[tuple[str | None, int, int]] = []

    async def steps(pilot: Pilot[None]) -> None:
        await pilot.press("home")
        for selector in ("#source", "#state-box", "#detail-box"):
            await pilot.click(selector, offset=(5, 2))
            await _settle(app, pilot)
            before = app.shown.cursor.upto if app.shown.cursor else -1
            await pilot.press("right")
            await _settle(app, pilot)
            after = app.shown.cursor.upto if app.shown.cursor else -1
            steps_seen.append((app.focused.id if app.focused else None, before, after))
            await pilot.press("home")

    _drive(app, steps)
    assert steps_seen == [(None, 0, 1)] * 3
    assert views.legend().plain == "⊡ Gate  ◴ Measurement"


def test_arrows_scroll_the_source_past_the_circuits_lines(runs: dict[str, Path]) -> None:
    """With no line left to step to, ↑ ↓ scroll the source; Page Up and Down scroll a page."""
    app = QisDebugApp(runs["buggy"])
    seen: dict[str, int] = {}

    async def steps(pilot: Pilot[None]) -> None:
        source = app.query_one("#source", SourceView)
        await pilot.press("home")
        await _settle(app, pilot)
        seen["upto"] = app.shown.cursor.upto if app.shown.cursor else -1
        seen["before"] = source.scroll_offset.y
        await pilot.press("up", "up")
        await _settle(app, pilot)
        seen["after_up"] = source.scroll_offset.y
        seen["still"] = app.shown.cursor.upto if app.shown.cursor else -1
        await pilot.press("pagedown")
        await _settle(app, pilot)
        seen["after_page"] = source.scroll_offset.y

    app_size = (160, 12)

    async def main() -> None:
        async with app.run_test(size=app_size) as pilot:
            await _settle(app, pilot)
            await steps(pilot)

    asyncio.run(main())
    assert seen["still"] == seen["upto"] == 0
    assert seen["after_up"] == seen["before"] - 2
    assert seen["after_page"] > seen["after_up"]


def test_coverage_lists_checks_and_goes_to_their_lines(runs: dict[str, Path]) -> None:
    """The Coverage tab names every check; checks sharing a line open together; a line goes there.

    S2 and S3 both examine the circuit measured on line 17, which once gave
    two list entries the same id and crashed the tab.
    """
    app = QisDebugApp(runs["buggy"])
    seen: dict[str, str] = {}

    async def steps(pilot: Pilot[None]) -> None:
        await pilot.press("2")
        listed = app.query_one("#coverage-list", OptionList)
        listed.focus()
        prompts = [str(listed.get_option_at_index(i).prompt) for i in range(listed.option_count)]
        seen["rows"] = " | ".join(prompts)
        listed.highlighted = listed.get_option_index("check:S1")
        await pilot.press("enter")
        await _settle(app, pilot)
        seen["explained"] = _text(app, "#coverage-detail")
        listed.highlighted = listed.get_option_index("check:S3")
        await pilot.press("enter")
        await _settle(app, pilot)
        listed.highlighted = listed.get_option_index("check:S2")
        await pilot.press("enter")
        await _settle(app, pilot)
        seen["shared"] = " | ".join(
            str(listed.get_option_at_index(i).prompt)
            for i in range(listed.option_count)
            if (listed.get_option_at_index(i).id or "").startswith(("at:S2|", "at:S3|"))
        )
        listed.highlighted = listed.get_option_index("at:S1|buggy.py:16")
        await pilot.press("enter")
        await _settle(app, pilot)
        seen["status"] = _text(app, "#status")
        seen["selected"] = app.shown.selected.id if app.shown.selected else ""

    _drive(app, steps)
    assert "S1  Unused derived circuit" in seen["rows"] and "E1  Your assertions" in seen["rows"]
    assert "n/a: no assertions in this run" in seen["rows"]
    assert "never used" in seen["explained"] and "Status: problem" in seen["explained"]
    assert seen["selected"] == "S1-1" and "line 16" in seen["status"]
    assert seen["shared"].count("Go to line 17") == 2


def test_diagram_shows_the_values_parameters_were_bound_to(tmp_path: Path) -> None:
    """p02 binds [pi, 0] by position: the diagram shows theta=0 and alpha=π, the S6 mix-up."""
    run_path = record_script("buggy.py", CORPUS / "p02_positional_parameters", tmp_path / "runs")
    run = query.load(run_path)[1]
    def symbolic(program_id: str) -> bool:
        ops = query.program(run, program_id).ops
        return any(isinstance(value, str) for op in ops for value in op.params)

    unbound = next(p for p in run.programs if symbolic(p.id))
    view = query.program(run, unbound.id)
    assert view.bindings == {"theta": [0.0], "alpha": [pytest.approx(3.141592653589793)]}
    labels = {text for op in view.ops for text in diagram.cells(op, view.bindings).values()}
    assert {"ry(theta=0)", "rz(alpha=π)"} <= labels
    sweep = {"theta": [0.0, 1.5707963267948966, 3.141592653589793, 1.0]}
    swept = diagram.cells(_op(0, "ry", [0], "", params=["theta"]), sweep)
    assert swept == {0: "ry(theta (4 values))"}


def test_tab_visits_each_tab_source_and_copy_control(runs: dict[str, Path]) -> None:
    """Tab visits the actions in reading order and Shift+Tab goes back."""
    app = QisDebugApp(runs["buggy"])

    async def steps(pilot: Pilot[None]) -> None:
        tabs = app.query_one("#tabs", TabbedContent)
        tab_bar = tabs.query_one(Tabs)
        bar_background = tab_bar.styles.background
        await pilot.click("#finding-list", offset=(5, 2))
        await _settle(app, pilot)
        assert app.focused is None
        await pilot.click("#tabs Tab#--content-tab-coverage")
        await _settle(app, pilot)
        assert app.focused is None
        await pilot.press("1", "tab")
        assert app.focused is tabs.get_tab("findings")
        await pilot.press("tab")
        assert tabs.active == "findings" and app.focused is tabs.get_tab("coverage")
        await pilot.hover(tabs.get_tab("runs"))
        buttons = [tabs.get_tab(name) for name in ("findings", "coverage", "runs")]
        for tab in buttons:
            fill = app.screen.get_style_at(tab.region.x + 1, tab.region.y).bgcolor
            assert (fill != tab_bar.rich_style.bgcolor) == (tab.has_focus or tab is buttons[0])
        assert tab_bar.styles.background == bar_background
        await pilot.press("enter")
        await _settle(app, pilot)
        assert app.focused is app.query_one("#coverage-list")
        assert tab_bar.styles.background == bar_background
        await pilot.press("tab")
        assert app.focused is tabs.get_tab("runs")
        assert tabs.active == "coverage"
        await pilot.press("tab", "up")
        await _settle(app, pilot)
        source = app.query_one("#source", SourceView)
        assert app.focused is source and source.marks.cursor == 11
        for name in ("circuit", "copy-circuit", "state-box", "copy-state"):
            await pilot.press("tab")
            assert app.focused is app.query_one(f"#{name}")
        await pilot.press("tab")
        assert app.focused is tabs.get_tab("findings")
        await pilot.press("shift+tab")
        assert app.focused is app.query_one("#copy-state")
        await pilot.press("escape")
        assert app.focused is None
        await pilot.resize_terminal(74, 34)
        await pilot.press("tab", "tab", "tab")
        assert app.focused is buttons[-1]
        assert buttons[-1].region.right <= app.query_one("#left").region.right
        for before, after in zip(buttons, buttons[1:]):
            gap = before.region.right
            assert after.region.x == gap + 1
            background = app.screen.get_style_at(gap, before.region.y).bgcolor
            assert background == tab_bar.rich_style.bgcolor
        for control in ("#copy-circuit", "#copy-state"):
            assert app.screen.can_view_entire(app.query_one(control))

    _drive(app, steps)


def test_d_shows_qiskits_own_text_drawing(runs: dict[str, Path]) -> None:
    """d swaps the diagram for Qiskit's text drawing of the circuit so far, and back.

    Qiskit's drawer reads sys.stdout.encoding, which Textual's captured
    stdout lacks; this once crashed the worker.
    """
    app = QisDebugApp(runs["buggy"])
    seen: dict[str, str] = {}

    async def steps(pilot: Pilot[None]) -> None:
        await pilot.press("end", "d")
        await _settle(app, pilot)
        seen["qiskit"] = _circuit(app)
        seen["head"] = _text(app, "#circuit-head")
        await pilot.press("d")
        await _settle(app, pilot)
        seen["ours"] = _circuit(app)

    _drive(app, steps)
    assert "q_0:" in seen["qiskit"] and "M" in seen["qiskit"]
    assert "Qiskit's drawing" in seen["head"]
    assert "q₀" in seen["ours"] and "╩" in seen["ours"]


WIDE_CIRCUIT = """
from qiskit import QuantumCircuit
from qiskit.providers.basic_provider import BasicSimulator

qc = QuantumCircuit(12, 12)
for layer in range(30):
    for q in range(11):
        qc.cx(q, q + 1)
qc.measure(range(12), range(12))
BasicSimulator().run(qc, shots=10).result()
"""


def test_circuit_scrolls_and_goes_full_screen(tmp_path: Path) -> None:
    """Shift+arrows scroll the circuit, z shows it over the whole terminal, Esc puts it back.

    The circuit is wider and taller than its pane: the top rows stay put
    while the qubit rows scroll, and a cursor step brings the cursor's
    column back after a sideways scroll.
    """
    (tmp_path / "wide.py").write_text(WIDE_CIRCUIT)
    app = QisDebugApp(record_script("wide.py", tmp_path, tmp_path / "r"))
    seen: dict[str, int] = {}
    heads: list[str] = []

    async def steps(pilot: Pilot[None]) -> None:
        pane = app.query_one("#circuit", CircuitView)
        right = app.query_one("#right")
        await pilot.press("end")
        await _settle(app, pilot)
        seen["start"] = app.pane.window.start if app.pane.window else -1
        await pilot.press("shift+left", "shift+left", "shift+down")
        await _settle(app, pilot)
        seen["scrolled"] = app.pane.window.start if app.pane.window else -1
        seen["top"] = pane.top
        seen["first row"] = pane.render_line(3).text.split()[0] == "q₁"
        await pilot.press("left")
        await _settle(app, pilot)
        seen["back"] = app.pane.window.start if app.pane.window else -1
        seen["width"] = right.region.width
        await pilot.press("z")
        await _settle(app, pilot)
        seen["zoomed"] = right.region.width
        heads.append(_text(app, "#copy-circuit"))
        await pilot.press("escape")
        await _settle(app, pilot)
        seen["restored"] = right.region.width
        rows = app.pane.window.rows if app.pane.window else []
        seen["drawn"] = max((len(row.plain) for row in rows), default=0)
        seen["pane"] = pane.size.width

    _drive(app, steps)
    # Near the end the window fills spare room by moving further left.
    assert seen["start"] > 8 and seen["scrolled"] <= seen["start"] - 8
    assert seen["top"] == 3 and seen["first row"]
    assert seen["back"] == seen["start"]
    assert seen["zoomed"] == 160 and "⧉ copy" in heads[0]
    assert seen["restored"] == seen["width"]
    assert seen["pane"] - 6 <= seen["drawn"] <= seen["pane"]


P15 = CORPUS / "p15_baseline_regression"


def test_b_in_the_runs_tab_makes_a_run_the_baseline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Highlighting the known-good run and pressing b re-analyses the open run against it."""
    monkeypatch.setenv("QISDEBUG_BASELINE", "")
    directory = tmp_path / "runs"
    baseline = record_script("baseline.py", P15, directory)
    edited = record_script("buggy.py", P15, directory)
    app = QisDebugApp(edited)
    seen: dict[str, str] = {}

    async def steps(pilot: Pilot[None]) -> None:
        seen["before"] = "\n".join(_options(app.query_one("#finding-list", OptionList)))
        await pilot.press("tab", "tab", "tab", "enter")
        await _settle(app, pilot)
        runs = app.query_one("#run-list", OptionList)
        runs.highlighted = runs.get_option_index(query.run_id(baseline))
        await pilot.press("b")
        await _settle(app, pilot)
        seen["after"] = "\n".join(_options(app.query_one("#finding-list", OptionList)))
        seen["hint"] = _text(app, "#comparison")
        seen["runs"] = "\n".join(_options(runs))

    _drive(app, steps)
    assert "E2" not in seen["before"] and "E2" in seen["after"]
    assert "Findings compare with the baseline" in seen["hint"]
    rows = [row.partition("] ")[2] for row in seen["runs"].splitlines()]
    assert any(line.startswith("baseline.py") and "baseline" in line[12:] for line in rows)


def test_transpiled_circuits_can_be_stepped_through(tmp_path: Path) -> None:
    """A transpile output's ops are read back from its bytes, so what ran can be viewed.

    The transpiler builds its output inside Qiskit, where recording is off,
    so nothing was recorded for it; it used to show as a circuit with 0 ops.
    """
    run_path = record_script("buggy.py", CORPUS / "p08_stale_transpiled_circuit", tmp_path / "r")
    overview = viewer.overview(run_path)
    transpiled = [p for p in overview.programs if p.transpiled]
    assert len(transpiled) == 1 and transpiled[0].ops > 0
    run = query.load(run_path)[1]
    view = query.program(run, transpiled[0].id)
    assert len(view.ops) == transpiled[0].ops and all(op.at is None for op in view.ops)
    assert views.status(1, view.ops).endswith("transpiled instruction")
    assert query.state(run, transpiled[0].id, len(view.ops)).top


def test_text_drawing_shows_its_right_end_with_wire_labels() -> None:
    """A long unfolded drawing is cut to its last columns, the wire labels kept."""
    lines = [
        "     ┌───┐" + "─" * 300 + "┐",
        "q_0: ┤ H ├" + "─" * 300 + "┤",
        "     └───┘" + " " * 300,
    ]
    cut = drawings.right_end("\n".join(lines), 60).splitlines()
    assert all(len(line) <= 60 for line in cut)
    assert cut[1].startswith("q_0: ┤…") and cut[1].endswith("┤")


def test_rerun_reuses_the_unchanged_recording(runs: dict[str, Path], tmp_path: Path) -> None:
    """Both reruns keep the current file and its findings when the recording is unchanged."""
    directory = tmp_path / "runs"
    directory.mkdir()
    original = directory / runs["buggy"].name
    shutil.copy(runs["buggy"], original)
    app = QisDebugApp(original)
    seen: list[tuple[str, list[str]]] = []

    async def steps(pilot: Pilot[None]) -> None:
        for _ in range(2):
            await pilot.press("r")
            for _ in range(60):
                await _settle(app, pilot)
                if not app.busy and app.shown.overview and not app.shown.overview.analysing:
                    break
            overview = app.shown.overview
            assert overview is not None and app.message is None, app.message
            seen.append((app.path.name, [f.id for f in overview.findings]))

    _drive(app, steps)
    assert [ids for _, ids in seen] == [["S1-1"], ["S1-1"]]
    assert {name for name, _ in seen} == {original.name}
    assert list(directory.glob("*.qdrun")) == [original]


def test_terminal_view_reads_runs_only_through_core() -> None:
    """The app imports from core only query, viewer, runfile, errors and the model."""
    tree = ast.parse(Path(app_module.__file__).read_text(encoding="utf-8"))
    imported = {
        node.module
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module and node.level == 2
    }
    assert imported == {"core", "core.errors", "core.model", "core.query"}


def test_open_tui_needs_the_tui_extra(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without Textual, open_tui raises ExtraMissingError with the install line."""
    monkeypatch.setattr(tui.importlib.util, "find_spec", lambda name: None)
    with pytest.raises(tui.ExtraMissingError, match=r"qisdebug\[tui\]"):
        tui.open_tui("x.qdrun")


def test_module_entry_reports_errors(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    """python -m qisdebug.tui on a missing run exits 2 with the reason."""
    from qisdebug.tui.__main__ import main

    assert main([str(tmp_path / "missing.qdrun")]) == 2
    assert "no run file" in capsys.readouterr().err


def test_selecting_source_copies_the_code_without_line_numbers(
    runs: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A mouse drag over the source copies the code it covers, as soon as the button is released."""
    copied: list[str] = []
    monkeypatch.setattr(app_module.clipboard, "remote", lambda: False)
    monkeypatch.setattr(app_module.clipboard, "copy", lambda text: copied.append(text) or True)
    app = QisDebugApp(runs["buggy"])
    expected: list[str] = []

    async def steps(pilot: Pilot[None]) -> None:
        source = app.query_one("#source", SourceView)
        assert source.excerpt is not None
        lines = [line.text for line in source.excerpt.lines]
        top = next(i for i in range(len(lines) - 1) if len(lines[i]) > 8 and len(lines[i + 1]) > 8)
        row = top - source.scroll_offset.y
        expected.append("\n".join([lines[top][2:], lines[top + 1][:7]]))
        await pilot.mouse_down("#source", offset=(source_module.GUTTER + 2, row))
        await pilot.hover("#source", offset=(source_module.GUTTER + 6, row + 1))
        await pilot.mouse_up("#source", offset=(source_module.GUTTER + 6, row + 1))
        await pilot.pause(0.1)

    _drive(app, steps)
    assert copied == expected


def test_copy_links_copy_the_circuit_state_and_finding(
    runs: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The circuit's link copies a picture; the finding's and state's copy text.

    A divider drag selects nothing.
    """
    copied: list[str] = []
    images: list[bytes] = []
    monkeypatch.setattr(app_module.clipboard, "remote", lambda: False)
    monkeypatch.setattr(app_module.clipboard, "copy", lambda text: copied.append(text) or True)
    monkeypatch.setattr(app_module.clipboard, "copy_image", lambda png: images.append(png) or True)
    app = QisDebugApp(runs["buggy"])
    seen: dict[str, str] = {}

    async def steps(pilot: Pilot[None]) -> None:
        assert all(not widget.allow_select for widget in app.query(panes.CopyAction))
        app.query_one("#circuit", CircuitView).focus()
        await pilot.press("tab", "enter")
        await _settle(app, pilot)
        await pilot.click("#copy-finding", offset=(3, 0))
        await pilot.press("tab", "tab", "space")
        divider = app.query_one(".divider", panes.Divider)
        await pilot.mouse_down(divider)
        await pilot.hover("#source", offset=(20, 3))
        await pilot.mouse_up("#source", offset=(20, 3))
        await pilot.pause(0.1)
        seen["selected"] = app.screen.get_selected_text() or ""

    _drive(app, steps)
    assert len(images) == 1 and images[0].startswith(b"\x89PNG")
    finding, state = copied[0], copied[1]
    assert finding.startswith("PROBLEM S1 buggy.py:")
    assert state.startswith("|q₁ q₀⟩") and "|00⟩" in state
    assert seen["selected"] == ""


def test_over_ssh_the_circuit_is_copied_as_text(
    runs: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """No picture can reach the user's machine over SSH, so the text drawing is copied."""
    monkeypatch.setattr(app_module.clipboard, "remote", lambda: True)
    app = QisDebugApp(runs["buggy"])
    seen: dict[str, str] = {}

    async def steps(pilot: Pilot[None]) -> None:
        await pilot.click("#copy-circuit", offset=(3, 0))
        await pilot.pause(0.1)
        seen["copied"] = app.clipboard

    _drive(app, steps)
    assert "q₀" in seen["copied"] and "┤ M ├" in seen["copied"] and "╩" in seen["copied"]
