"""Terminal gate outlines, connectors and highlights as drawn in terminal cells."""

import pytest
from rich.console import Console
from test_tui_diagram import _op, _view

from qisdebug.core.model import Register
from qisdebug.core.query import OpGroup
from qisdebug.tui import diagram


@pytest.mark.parametrize("name", ["prep", "phase"])
def test_folded_function_connects_in_one_column(name: str) -> None:
    """Both even- and odd-width function boxes join the same cell on every row below."""
    groups = [OpGroup(function=name, op_start=0, op_end=0)]
    view = _view([_op(0, "cx", [0, 2], "")], groups)
    rows = diagram.draw(view, 1, 60, folded={0})
    connector = rows[4].plain.index("┬")
    for row in (5, 7, 8):
        assert rows[row].plain.index("│") == connector


@pytest.mark.parametrize("control,target,joint", [(0, 2, "┴"), (2, 0, "┬")])
def test_cx_x_target_joins_its_control_wire(control: int, target: int, joint: str) -> None:
    """The boxed X and control dot are centered on the wire from either direction."""
    view = _view([_op(0, "cx", [control, target], "")], [])
    rows = diagram.draw(view, 1, 60)
    control_row, target_row = 3 + 3 * control, 3 + 3 * target
    center = rows[control_row].plain.index("●")
    assert rows[control_row].plain[center - 1:center + 2] == "─●─"
    assert rows[target_row].plain[center - 2:center + 3] == "┤ X ├"
    edge = target_row - 1 if control < target else target_row + 1
    assert rows[edge].plain[center] == joint
    console = Console()
    assert not rows[edge].get_style_at_offset(console, center).bold
    for row in range(min(control_row, edge) + 1, max(control_row, edge)):
        assert rows[row].plain[center] in {"│", "┼"}


def test_cz_uses_filled_circles_on_both_wires() -> None:
    """Both marks in the CZ are round and aligned with their connecting wire."""
    rows = diagram.draw(_view([_op(0, "cz", [0, 2], "")], []), 1, 60)
    center = rows[3].plain.index("●")
    assert rows[6].plain[center] == "┼" and rows[9].plain[center] == "●"
    assert [rows[row].plain[center] for row in (4, 5, 7, 8)] == ["│"] * 4


def test_warning_gate_and_its_connector_keep_their_color_at_the_cursor() -> None:
    """The cursor can sit on a warning without masking the warning's color."""
    view = _view([_op(0, "cx", [0, 2], "")], [])
    rows = diagram.draw_window(view, 1, 60, diagram.Options(target=(0, 0), severity="warning")).rows
    center = rows[3].plain.index("●")
    color = diagram.FINDING_CURSOR_FILL["warning"].bgcolor
    console = Console()
    assert all(row.get_style_at_offset(console, center).bgcolor == color for row in rows[3:10])


@pytest.mark.parametrize("light", [False, True])
def test_inactive_findings_and_selected_findings_have_distinct_shades(light: bool) -> None:
    """The current finding is darker than the other warning or problem gates."""
    ops = [_op(0, "h", [0], ""), _op(1, "x", [1], "")]
    findings = (diagram.GateFinding(0, 0, "warning"), diagram.GateFinding(1, 1, "problem"))
    options = diagram.Options(findings=findings, light=light)
    fills = diagram.LIGHT_FINDING_FILL if light else diagram.FINDING_FILL
    selected = diagram.LIGHT_FINDING_CURSOR_FILL if light else diagram.FINDING_CURSOR_FILL
    console = Console()
    for upto in (0, 1, 2):
        rows = diagram.draw_window(_view(ops, []), upto, 60, options).rows
        for index, label, row in ((0, "h", rows[3]), (1, "x", rows[6])):
            expected = (selected if index == upto - 1 else fills)[findings[index].severity]
            actual = row.get_style_at_offset(console, row.plain.index(label)).bgcolor
            assert actual == expected.bgcolor


def test_cursor_fills_only_the_gate_at_the_current_instruction() -> None:
    """Parallel gates share a column. Moving the cursor changes only the gate it fills."""
    view = _view([_op(0, "h", [0], ""), _op(1, "h", [1], "")], [])
    console = Console()
    for upto, selected in ((1, 3), (2, 6)):
        rows = diagram.draw(view, upto, 60)
        offset = rows[selected].plain.index("┤")
        for row in rows[selected - 1 : selected + 2]:
            assert all(
                row.get_style_at_offset(console, i).bgcolor == diagram.CURSOR_FILL.bgcolor
                for i in range(offset, offset + 5)
            )
            assert row.get_style_at_offset(console, offset + 5).bgcolor is None
        other = rows[6 if selected == 3 else 3]
        assert other.get_style_at_offset(console, offset + 2).bgcolor is None


def test_cursor_fills_the_whole_controlled_phase_gate() -> None:
    """The control, target and connecting wires share one gate-sized colored region."""
    phase = _op(0, "cp", [2, 0], "", params=[1.5707963267948966])
    other = _op(1, "h", [3], "")
    view = _view([phase, other], [], qubits=4)
    rows = diagram.draw(view, 1, 70)
    console = Console()
    left = rows[3].plain.index("┤")
    right = rows[3].plain.index("├") + 1
    assert "p(π/2)" in rows[3].plain and "●" in rows[9].plain and "┼" in rows[6].plain
    for row in rows[2:5]:
        assert all(
            row.get_style_at_offset(console, cell).bgcolor == diagram.CURSOR_FILL.bgcolor
            for cell in range(left, right)
        )
        assert row.get_style_at_offset(console, right).bgcolor is None
    center = rows[9].plain.index("●")
    for row in rows[5:10]:
        assert all(
            row.get_style_at_offset(console, cell).bgcolor == diagram.CURSOR_FILL.bgcolor
            for cell in range(center - 1, center + 2)
        )
        assert row.get_style_at_offset(console, center + 2).bgcolor is None
    assert rows[10].get_style_at_offset(console, center).bgcolor is None
    assert all(
        rows[12].get_style_at_offset(console, cell).bgcolor is None for cell in range(left, right)
    )


def test_cursor_fills_measurement_connectors_and_the_classical_index() -> None:
    """The fill follows the measurement box and its bus, including the local bit index."""
    view = _view([_op(0, "measure", [0], "", clbits=[1])], [])
    view.program.num_clbits = 2
    view.program.cregs = [Register(name="result", bits=[0, 1])]
    rows = diagram.draw(view, 1, 60)
    console = Console()
    for row, glyph in ((2, "┌"), (4, "╥"), (5, "║"), (12, "╩"), (13, "1")):
        offset = rows[row].plain.rindex(glyph)
        style = rows[row].get_style_at_offset(console, offset)
        assert style.bgcolor == diagram.CURSOR_FILL.bgcolor
    assert rows[2].get_style_at_offset(console, rows[2].plain.index("┐") + 1).bgcolor is None


def test_cursor_fills_only_drawn_barrier_marks() -> None:
    """A sparse barrier colors its marks and leaves intervening qubit wires alone."""
    rows = diagram.draw(_view([_op(0, "barrier", [0, 2], "")], []), 1, 60)
    console = Console()
    for row in (*rows[2:5], *rows[8:11]):
        offset = row.plain.index("░")
        assert row.get_style_at_offset(console, offset).bgcolor == diagram.CURSOR_FILL.bgcolor
        assert row.get_style_at_offset(console, offset + 1).bgcolor is None
    between = rows[2].plain.index("░")
    assert rows[6].get_style_at_offset(console, between).bgcolor is None
