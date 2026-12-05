"""Mouse navigation on the terminal circuit drawing."""

from pathlib import Path

from _helpers import record_script
from test_tui import _drive, _settle
from textual.geometry import Offset
from textual.pilot import Pilot

from qisdebug.tui.app import QisDebugApp
from qisdebug.tui.circuit import CircuitView
from qisdebug.tui.source import SourceView


def test_clicking_gates_moves_the_instruction_cursor(tmp_path: Path) -> None:
    """Packed gates and their connectors select the correct instruction and source line."""
    (tmp_path / "example.py").write_text(
        "from qiskit import QuantumCircuit\n"
        "circuit = QuantumCircuit(10, 1)\n"
        "circuit.h(0)\n"
        "circuit.h(1)\n"
        "circuit.cx(0, 2)\n"
        "circuit.measure(2, 0)\n",
        encoding="utf-8",
    )
    app = QisDebugApp(record_script("example.py", tmp_path, tmp_path / "runs"))

    async def steps(pilot: Pilot[None]) -> None:
        await pilot.press("home")
        await _settle(app, pilot)
        pane = app.query_one("#circuit", CircuitView)
        source = app.query_one("#source", SourceView)

        def cell(row: int, column: int) -> Offset:
            origin = pane.content_region.offset - pane.region.offset
            return origin + (column, len(pane.pinned) + row - pane.top)

        async def pick(row: int, symbol: str, upto: int) -> None:
            offset = cell(row, pane.body[row].plain.index(symbol))
            await pilot.hover(pane, offset=offset)
            assert pane.styles.pointer == "pointer"
            await pilot.click(pane, offset=offset)
            await _settle(app, pilot)
            assert app.shown.cursor is not None and app.shown.cursor.upto == upto
            assert source.marks.cursor == upto + 2
            assert app.shown.state is not None and app.shown.state.upto_op == upto

        await pick(4, "h", 2)
        await pilot.hover(pane, offset=cell(4, 0))
        assert pane.styles.pointer == "default"
        await pilot.click(pane, offset=cell(4, 0))
        assert app.shown.cursor is not None and app.shown.cursor.upto == 2

        await pick(4, "┼", 3)
        await pick(1, "h", 1)
        pane.scroll_rows(pane.max_top())
        await pilot.pause()
        assert pane.top > 0
        await pick(31, "╩", 4)

        await pilot.press("home", "F")
        pane.scroll_rows(-pane.top)
        await pilot.pause()
        await pick(1, "<module>", 4)

    _drive(app, steps)
