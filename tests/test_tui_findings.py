"""Navigate source links in terminal findings."""

from pathlib import Path

import pytest

from _helpers import record_script
from test_tui import _drive, _settle, _text
from textual.pilot import Pilot

from qisdebug.tui.app import QisDebugApp
from qisdebug.tui.source import SourceTabs, SourceView


@pytest.mark.rule("S10")
def test_finding_description_and_next_step_link_to_the_other_file(tmp_path: Path) -> None:
    """Click the inline reference in the finding row and again in its next step."""
    (tmp_path / "oracle.py").write_text(
        "def mark(qc):\n    qc.ccx(0, 1, 2)\n    qc.z(2)\n", encoding="utf-8"
    )
    (tmp_path / "example.py").write_text(
        "from qiskit import AncillaRegister, ClassicalRegister, QuantumCircuit, QuantumRegister\n"
        "from qiskit.providers.basic_provider import BasicSimulator\n"
        "from oracle import mark\n"
        "search = QuantumRegister(2)\n"
        "ancilla = AncillaRegister(1)\n"
        "result = ClassicalRegister(2)\n"
        "qc = QuantumCircuit(search, ancilla, result)\n"
        "qc.h(search)\n"
        "mark(qc)\n"
        "qc.h(search)\n"
        "qc.measure(search, result)\n"
        "BasicSimulator().run(qc, shots=32, seed_simulator=7).result()\n",
        encoding="utf-8",
    )
    app = QisDebugApp(record_script("example.py", tmp_path, tmp_path / "runs"))

    async def steps(pilot: Pilot[None]) -> None:
        source = app.query_one("#source", SourceView)
        tabs = app.query_one(SourceTabs)
        assert "example.py, line 10" in _text(app, "#detail")
        for selector in ("#finding-list", "#detail"):
            assert source.file == "oracle.py" and source.marks.cursor == 3
            assert tabs.selected_file == source.file
            region = app.query_one(selector).region
            offset = next(
                (x, y) for y in range(region.height) for x in range(region.width)
                if app.screen.get_style_at(region.x + x, region.y + y).meta.get("@click")
                == "app.go_to_source('example.py', 10)"
            )
            assert await pilot.click(selector, offset=offset)
            await _settle(app, pilot)
            assert source.file == "example.py" and source.marks.cursor == 10
            assert tabs.selected_file == source.file
            assert app.shown.selected and app.shown.selected.rule == "S10"
            await pilot.press("n")
            await _settle(app, pilot)

    _drive(app, steps)


def test_source_tabs_scroll_without_moving_the_circuit_cursor(multi_file_run: Path) -> None:
    """The file strip switches and reveals its active tab by keyboard or mouse."""
    app = QisDebugApp(multi_file_run)

    async def steps(pilot: Pilot[None]) -> None:
        tabs = app.query_one(SourceTabs)
        source = app.query_one(SourceView)
        scroller = tabs.query_one("#tabs-scroll")
        key = app.query_one("#source-key")
        assert key.display and key.region.y >= source.region.bottom
        assert tabs.tab_count == 9 and scroller.max_scroll_x > 0
        await pilot.press("home")
        for _ in range(5):
            await pilot.press("tab")
            if app.focused is tabs:
                break
        await _settle(app, pilot)
        assert app.focused is tabs and source.file == "main.py"
        active, inactive = tabs.get_tab("source-file-0"), tabs.get_tab("source-file-1")
        assert active and inactive and active.styles.background != inactive.styles.background
        cursor = app.shown.cursor
        await pilot.press(*(["right"] * 8))
        await _settle(app, pilot)
        assert source.file == tabs.selected_file == "operation_piece_7.py"
        assert scroller.scroll_x > 0 and app.shown.cursor == cursor
        previous = app.query_one("#source-file-7")
        offset = max(scroller.region.x - previous.region.x + 1, 2)
        assert await pilot.click(previous, offset=(offset, 0))
        await _settle(app, pilot)
        assert source.file == "operation_piece_6.py" and app.shown.cursor == cursor
        await pilot.press("escape", "home")
        await _settle(app, pilot)
        assert tabs.selected_file == source.file == "main.py"

    _drive(app, steps)
