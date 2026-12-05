"""Navigate source links in terminal findings."""

from pathlib import Path

from _helpers import record_script
from test_tui import _drive, _settle, _text
from textual.pilot import Pilot

from qisdebug.tui.app import QisDebugApp
from qisdebug.tui.source import SourceView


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
        assert "example.py, line 10" in _text(app, "#detail")
        for selector in ("#finding-list", "#detail"):
            assert source.file == "oracle.py" and source.marks.cursor == 3
            region = app.query_one(selector).region
            offset = next(
                (x, y) for y in range(region.height) for x in range(region.width)
                if app.screen.get_style_at(region.x + x, region.y + y).meta.get("@click")
                == "app.go_to_source('example.py', 10)"
            )
            assert await pilot.click(selector, offset=offset)
            await _settle(app, pilot)
            assert source.file == "example.py" and source.marks.cursor == 10
            assert app.shown.selected and app.shown.selected.rule == "S10"
            await pilot.press("n")
            await _settle(app, pilot)

    _drive(app, steps)
