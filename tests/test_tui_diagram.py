"""The terminal view's drawing: stepping, the text circuit, the state table and times.

These draw without starting the app; tests/test_tui.py drives the app itself.
"""

from __future__ import annotations

import io
import re
from datetime import datetime

from rich.console import Console

from qisdebug.core import drawings, viewer
from qisdebug.core.model import Program, Register
from qisdebug.core.query import Amplitude, OpGroup, OpView, ProgramView, StateView
from qisdebug.tui import cursor, diagram, views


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

def test_cells_name_a_parameter_bound_to_several_values_by_their_count() -> None:
    """A parameter swept over several values is drawn with how many there are."""
    sweep = {"theta": [0.0, 1.5707963267948966, 3.141592653589793, 1.0]}
    swept = diagram.cells(_op(0, "ry", [0], "", params=["theta"]), sweep)
    assert swept == {0: "ry(theta (4 values))"}


def test_layout_packs_within_groups_and_folds() -> None:
    """Ops share a column only when their rows don't overlap, and never across groups."""
    columns = diagram.layout(_view(OPS, GROUPS))
    assert [c.ops for c in columns] == [[0, 1], [2], [3], [4]]
    folded = diagram.layout(_view(OPS, GROUPS), {1})
    expected = [([0, 1], None), ([2, 3], "entangle"), ([4], None)]
    assert [(c.ops, c.folded) for c in folded] == expected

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
