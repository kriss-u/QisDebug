"""A circuit drawn in text from its recorded instructions, around the cursor.

The layout follows the window's: instructions are packed into columns
within each function group (a run of instructions added by one function),
never across groups, so a group can be folded into a single block. Each
column is as early as the qubits it spans allow. Only the columns that fit
the given width are drawn, chosen so the cursor's column is visible.

Each qubit takes three rows, so a gate is a box around its label (the
box's top, the wire through its middle, its bottom); controls, swaps and
barriers are single marks on the wire. Instructions already
applied are drawn normally and later ones are dimmed. The instruction at
the cursor and instructions a finding points at have a colored background
covering their boxes and any connecting lines.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import NamedTuple

from rich.cells import cell_len
from rich.style import Style
from rich.text import Text

from ..core.model import Severity
from ..core.query import OpView, ProgramView
from .notation import indexed_name, pi_multiple, qubit_labels, register_positions

WIRE = "─"
CLASSICAL_WIRE = "═"
LABEL_WIDTH = 20
SHOWN_VALUES = 3
Bindings = dict[str, list[float]]
ONE_CONTROL = frozenset(
    {
        "cx",
        "cy",
        "cz",
        "ch",
        "cp",
        "crx",
        "cry",
        "crz",
        "cu",
        "cu1",
        "cu3",
        "csx",
        "cs",
        "csdg",
        "cswap",
        "cphase",
        "cnot",
    }
)
TWO_CONTROLS = frozenset({"ccx", "ccz", "rccx", "toffoli"})
NOT_TARGETS = frozenset({"x", "cnot"})
FIXED = {"barrier": "░", "reset": "|0⟩", "swap": "×"}
STYLE_LATER = "dim"
# Keep strokes at their normal weight so terminals use the same wire glyphs at the cursor.
CURSOR_FILL = Style(color="#ffffff", bgcolor="#4169ab", dim=False)
LIGHT_CURSOR_FILL = Style(color="#193d77", bgcolor="#d6e7ff", dim=False)
FINDING_FILL = {
    "problem": Style(color="#ffd5d4", bgcolor="#694649", dim=False),
    "warning": Style(color="#ffebbf", bgcolor="#635131", dim=False),
}
FINDING_CURSOR_FILL = {
    "problem": Style(color="#ffffff", bgcolor="#73323b", dim=False),
    "warning": Style(color="#ffffff", bgcolor="#65470f", dim=False),
}
LIGHT_FINDING_FILL = {
    "problem": Style(color="#842925", bgcolor="#fce9e6", dim=False),
    "warning": Style(color="#714707", bgcolor="#fff2ce", dim=False),
}
LIGHT_FINDING_CURSOR_FILL = {
    "problem": Style(color="#792522", bgcolor="#f4c3bf", dim=False),
    "warning": Style(color="#604006", bgcolor="#f4d994", dim=False),
}
ROWS_PER_QUBIT = 3
GATE_STEP = "gate_step"
CONTROL_MARK = "●"
# Marks drawn on the wire itself; anything else is a label drawn in a box.
MARKS = frozenset({CONTROL_MARK, "×", "░"})
FOLD = "▒"


def _number(value: float | str) -> str:
    """Return a parameter as text, as a multiple of pi when it is one."""
    if isinstance(value, str):
        return value[:8]
    return pi_multiple(value) or f"{value:.3g}"


def _parameter(value: float | str, bindings: Bindings) -> str:
    """Return a parameter as text, with the value(s) it was bound to: ``zeta=π/2``."""
    if not isinstance(value, str) or value not in bindings:
        return _number(value)
    bound = bindings[value]
    if len(bound) > SHOWN_VALUES:
        return f"{value} ({len(bound)} values)"
    return f"{value}={'|'.join(_number(v) for v in bound)}"


def _label(name: str, params: list[float | str], bindings: Bindings) -> str:
    """Return a gate's name with its parameters (and their bound values), cut to ``LABEL_WIDTH``."""
    shown = ",".join(_parameter(p, bindings) for p in params)
    text = name if not params else f"{name}({shown})"
    return text if len(text) <= LABEL_WIDTH else text[: LABEL_WIDTH - 1] + "…"


def _controls(op: OpView) -> int:
    """Return how many of ``op``'s leading qubits are controls."""
    if op.name in ONE_CONTROL:
        return 1
    if op.name in TWO_CONTROLS:
        return 2
    if op.name.startswith("mc") or (op.name[:1] == "c" and op.name[1:2].isdigit()):
        return max(len(op.qubits) - 1, 0)
    return 0


def _controlled(op: OpView, controls: int, bindings: Bindings) -> dict[int, str]:
    """Mark each control with a filled circle and each target with the base gate."""
    drawn = {q: CONTROL_MARK for q in op.qubits[:controls]}
    if op.name.startswith(("mc", "c3", "c4")):
        base = op.name.lstrip("mc0123456789")
    elif op.name[:controls] == "c" * controls:
        base = op.name[controls:]
    else:
        base = op.name.lstrip("cm")
    for q in op.qubits[controls:]:
        if base in NOT_TARGETS:
            drawn[q] = "X"
        elif base == "z" and not op.params:
            drawn[q] = CONTROL_MARK
        else:
            drawn[q] = FIXED.get(base) or _label(base, op.params, bindings)
    return drawn


def cells(op: OpView, bindings: Bindings | None = None) -> dict[int, str]:
    """Return what ``op`` draws on each qubit it acts on, with parameters' bound values."""
    bindings = bindings or {}
    if not op.qubits:
        return {}
    if op.name == "measure":
        clbit = f"{op.clbits[0]}" if op.clbits else ""
        return {op.qubits[0]: f"M{clbit}"}
    controls = _controls(op)
    if controls:
        return _controlled(op, controls, bindings)
    label = FIXED.get(op.name) or _label(op.name, op.params, bindings)
    return {q: label for q in op.qubits}


@dataclass
class Column:
    """One drawn column: the instructions in it, or one folded function group."""

    ops: list[int] = field(default_factory=list)
    folded: str | None = None
    segment: int = 0
    width: int = 1


@dataclass
class Segment:
    """A run of instructions added by one function, with its columns."""

    function: str | None
    op_start: int
    op_end: int


def segments(view: ProgramView) -> list[Segment]:
    """Return the circuit split by function group, covering every instruction once."""
    found: list[Segment] = []
    position = 0
    for group in sorted(view.groups, key=lambda g: g.op_start):
        if group.op_start > position:
            found.append(Segment(None, position, group.op_start - 1))
        found.append(Segment(group.function, group.op_start, group.op_end))
        position = group.op_end + 1
    if position < len(view.ops):
        found.append(Segment(None, position, len(view.ops) - 1))
    return found


def toggle_folds(view: ProgramView, upto: int, folded: set[int], *, all_groups: bool) -> None:
    """Toggle the group at the cursor, or fold every group until all are folded."""
    groups = segments(view)
    if all_groups:
        if len(folded) == len(groups):
            folded.clear()
        else:
            folded.update(range(len(groups)))
        return
    index = max(upto - 1, 0)
    for number, group in enumerate(groups):
        if group.op_start <= index <= group.op_end:
            folded.symmetric_difference_update({number})
            return


class Wires(NamedTuple):
    """Wire labels and the destination row and local index of each classical bit."""

    labels: list[str]
    destinations: dict[int, tuple[int, int]]


def _wire_layout(view: ProgramView) -> Wires:
    program = view.program
    labels = qubit_labels(program.num_qubits, program.qregs)
    positions = register_positions(program.num_clbits, program.cregs)
    bundled = not any(op.name != "measure" and op.clbits for op in view.ops)
    buses: dict[int, int] = {}
    destinations: dict[int, tuple[int, int]] = {}
    for bit in range(program.num_clbits):
        position = positions.get(bit)
        if position is None:
            destinations[bit] = len(labels), bit
            labels.append(f"c{bit}")
            continue
        register, index = position
        if bundled:
            key = id(register)
            if key not in buses:
                buses[key] = len(labels)
                labels.append(f"{register.name} /{len(register.bits)}")
            destinations[bit] = buses[key], index
        else:
            destinations[bit] = len(labels), index
            labels.append(indexed_name(register.name, index))
    return Wires(labels, destinations)


def _span(op: OpView, wires: Wires) -> range:
    """Return the wire rows an instruction and its links cover."""
    rows = op.qubits + [wires.destinations[c][0] for c in op.clbits if c in wires.destinations]
    return range(min(rows), max(rows) + 1) if rows else range(len(wires.labels))


def layout(view: ProgramView, folded: set[int] | None = None) -> list[Column]:
    """Return the columns of ``view``, with the segments numbered in ``folded`` drawn as one."""
    return _layout(view, _wire_layout(view), folded)


def _layout(view: ProgramView, wires: Wires, folded: set[int] | None) -> list[Column]:
    columns: list[Column] = []
    for number, segment in enumerate(segments(view)):
        indices = list(range(segment.op_start, segment.op_end + 1))
        if folded and number in folded:
            name = segment.function or "ops"
            label = name if len(name) <= LABEL_WIDTH else name[: LABEL_WIDTH - 1] + "…"
            columns.append(Column(indices, label, number, len(label) + 4))
            continue
        columns.extend(_pack(view, wires, indices, number))
    return columns


def _pack(view: ProgramView, wires: Wires, indices: list[int], segment: int) -> list[Column]:
    """Return instructions ``indices`` packed into columns, each as early as its rows allow."""
    level = [0] * max(len(wires.labels), 1)
    packed: list[Column] = []
    for index in indices:
        rows = [r for r in _span(view.ops[index], wires) if r < len(level)]
        at = max((level[r] for r in rows), default=0)
        while len(packed) <= at:
            packed.append(Column(segment=segment))
        packed[at].ops.append(index)
        for r in rows:
            level[r] = at + 1
    for column in packed:
        column.width = max(_op_width(view.ops[i], view.bindings) for i in column.ops)
    return packed


def _boxed(text: str) -> bool:
    """Return whether ``text`` is drawn in a box (a label) rather than as a mark on the wire."""
    return text not in MARKS and set(text) != {FOLD}


def _drawn_width(text: str) -> int:
    """Return the cells ``text`` needs: a box adds a border and a space on each side."""
    return len(text) + (4 if _boxed(text) else 2)


def _op_width(op: OpView, bindings: Bindings) -> int:
    """Return the width of an instruction's own box or wire marks."""
    return max((_drawn_width(text) for text in cells(op, bindings).values()), default=3)


def _cursor_column(columns: list[Column], upto: int) -> int:
    """Return the column holding the instruction under the cursor (-1 before the first)."""
    return next((c for c, column in enumerate(columns) if upto - 1 in column.ops), -1)


def _window(
    columns: list[Column], focus: int, room: int, first: int | None = None
) -> tuple[int, int]:
    """Return the ``[start, end)`` columns that fit ``room``.

    The window keeps ``focus`` near the middle, or starts at ``first`` when
    it is given (the reader scrolled), moving left only if the end is reached.
    """
    if not columns:
        return 0, 0
    if first is not None:
        start = min(max(first, 0), len(columns) - 1)
        end, used = start, columns[start].width + 1
        while end + 1 < len(columns) and used + columns[end + 1].width + 1 <= room:
            end += 1
            used += columns[end].width + 1
        while start > 0 and used + columns[start - 1].width + 1 <= room:
            start -= 1
            used += columns[start].width + 1
        return start, end + 1
    focus = min(max(focus, 0), len(columns) - 1)
    start = end = focus
    used = columns[focus].width + 1
    grew = True
    while grew:
        grew = False
        if end + 1 < len(columns) and used + columns[end + 1].width + 1 <= room:
            end += 1
            used += columns[end].width + 1
            grew = True
        if start > 0 and used + columns[start - 1].width + 1 <= room:
            start -= 1
            used += columns[start].width + 1
            grew = True
    return start, end + 1


def _centre(text: str, width: int, pad: str) -> str:
    """Return ``text`` centred in ``width`` characters of ``pad``."""
    left = (width - len(text)) // 2
    return pad * left + text + pad * (width - len(text) - left)


def _put(row: Text, glyph: str, width: int, pad: str, styles: tuple[str, str]) -> None:
    """Append ``glyph`` centred in ``width`` cells of ``pad``, styled ``styles[0]``.

    The padding gets ``styles[1]`` (the plain wire's).
    """
    size = cell_len(glyph)
    left = (width - size) // 2
    row.append(pad * left, style=styles[1])
    row.append(glyph, style=styles[0])
    row.append(pad * (width - size - left), style=styles[1])


class _ColumnCells(NamedTuple):
    marks: dict[int, str]
    links: set[int]
    measurement: tuple[int, int, int] | None = None


def _fold_span(view: ProgramView, column: Column) -> range:
    """Return the qubit rows occupied by a folded function box."""
    touched = [qubit for index in column.ops for qubit in view.ops[index].qubits] or [0]
    return range(min(touched), max(touched) + 1)


def _column_cells(view: ProgramView, wires: Wires, column: Column) -> _ColumnCells:
    """Return what ``column`` draws per qubit, and the qubits whose link goes on to the next.

    ``q`` in the links means a vertical line joins qubit ``q`` to ``q + 1``.
    """
    marks: dict[int, str] = {}
    links: set[int] = set()
    if column.folded is not None:
        span = _fold_span(view, column)
        for q in span:
            marks[q] = column.folded if q == span.start else FOLD * (column.width - 4)
        links.update(range(span.start, span.stop - 1))
        return _ColumnCells(marks, links)
    measurement = None
    for index in column.ops:
        op = view.ops[index]
        marks.update(cells(op, view.bindings))
        if op.name == "measure" and op.qubits and op.clbits:
            destination = wires.destinations.get(op.clbits[0])
            if destination is not None:
                marks[op.qubits[0]] = "M"
                measurement = (op.qubits[0], *destination)
        if len(op.qubits) > 1 and op.name != "barrier":
            links.update(range(min(op.qubits), max(op.qubits)))
    return _ColumnCells(marks, links, measurement)


class GateFinding(NamedTuple):
    """A finding's severity and inclusive instruction range."""

    start: int
    end: int
    severity: Severity


class _Step(NamedTuple):
    """The cursor position and the finding whose instructions are marked."""

    upto: int
    findings: tuple[GateFinding, ...]
    light: bool

    def fill(self, indices: range) -> Style | None:
        """Return the background for one gate or folded function."""
        current = self.upto - 1 in indices
        matched = {finding.severity for finding in self.findings
                   if indices.start <= finding.end and indices.stop > finding.start}
        if not matched:
            return (LIGHT_CURSOR_FILL if self.light else CURSOR_FILL) if current else None
        severity = "problem" if "problem" in matched else "warning"
        if self.light:
            return (LIGHT_FINDING_CURSOR_FILL if current else LIGHT_FINDING_FILL)[severity]
        return (FINDING_CURSOR_FILL if current else FINDING_FILL)[severity]


class _Placement(NamedTuple):
    """An instruction's wire span, own width and original instruction indices."""

    rows: range
    width: int
    indices: range


def _placements(view: ProgramView, wires: Wires, column: Column) -> list[_Placement]:
    """Return the independent instructions occupying the same drawn column."""
    if column.folded is not None:
        return [
            _Placement(
                _fold_span(view, column), column.width, range(column.ops[0], column.ops[-1] + 1)
            )
        ]
    return [
        _Placement(
            _span(view.ops[i], wires), _op_width(view.ops[i], view.bindings), range(i, i + 1)
        )
        for i in column.ops
    ]


class _WireCell(NamedTuple):
    mark: str | None
    up: bool
    down: bool
    double: bool


def _box_edges(text: str, width: int, up: bool, down: bool, double: bool) -> tuple[str, str]:
    """Return a box's top and bottom around ``text``, with ``┴``/``┬`` where a link meets it."""
    inner = len(text) + 2
    left = (width - inner - 2) // 2
    middle = (width - 1) // 2 - left - 1

    def edge(left: str, right: str, joined: bool, joint: str) -> str:
        line = "─" * middle + (joint if joined else "─") + "─" * (inner - middle - 1)
        return left + line + right

    return edge("┌", "┐", up, "┴"), edge("└", "┘", down, "╥" if double else "┬")


def _draw_qubit(rows: list[Text], q: int, width: int, cell: _WireCell, style: str) -> None:
    """Append one column's three rows for qubit ``q``: what is on it, and links above and below."""
    mark, up, down, double = cell
    top, wire, bottom = rows[3 * q : 3 * q + 3]
    if mark is not None and _boxed(mark):
        edges = _box_edges(mark, width, up, down, double)
        _put(top, edges[0], width, " ", (style, ""))
        left = (width - len(mark) - 4) // 2
        wire.append(
            WIRE * left + f"┤ {mark} ├" + WIRE * (width - len(mark) - 4 - left), style=style
        )
        _put(bottom, edges[1], width, " ", (style, ""))
    else:
        if mark is not None:
            _put(wire, mark, width, WIRE, (style, style))
        elif up and down:
            _put(wire, "╫" if double else "┼", width, WIRE, (style, style))
        else:
            wire.append(WIRE * width, style=style)
        through = "░" if mark == "░" else ("║" if double else "│")
        _put(top, through if up or mark == "░" else " ", width, " ", (style, ""))
        _put(bottom, through if down or mark == "░" else " ", width, " ", (style, ""))
    wire.append(WIRE, style=style)
    top.append(" ")
    bottom.append(" ")


def _draw_classical(
    rows: list[Text], row: int, width: int, measurement: tuple[int, int, int] | None, style: str
) -> None:
    top, wire, bottom = rows[3 * row : 3 * row + 3]
    destination = measurement[1] if measurement else -1
    _put(top, "║" if row <= destination else " ", width, " ", (style, ""))
    glyph = "╩" if row == destination else ("╬" if row < destination else CLASSICAL_WIRE)
    _put(wire, glyph, width, CLASSICAL_WIRE, (style, style))
    if measurement is not None and row == destination:
        tail = str(measurement[2])
    else:
        tail = "║" if row < destination else " "
    _put(bottom, tail, width, " ", (style, ""))
    top.append(" ")
    wire.append(CLASSICAL_WIRE, style=style)
    bottom.append(" ")


def _draw_column(
    view: ProgramView, wires: Wires, column: Column, rows: list[Text], step: _Step
) -> None:
    """Append ``column`` to the quantum and classical wires."""
    drawn = _column_cells(view, wires, column)
    placements = _placements(view, wires, column)
    upcoming = {q for item in placements if item.indices.start >= step.upto for q in item.rows}
    source = drawn.measurement[0] if drawn.measurement else view.program.num_qubits
    for q in range(view.program.num_qubits):
        cell = _WireCell(
            drawn.marks.get(q), q - 1 in drawn.links or q > source,
            q in drawn.links or q >= source, q >= source,
        )
        _draw_qubit(rows, q, column.width, cell, STYLE_LATER if q in upcoming else "")
    for row in range(view.program.num_qubits, len(wires.labels)):
        style = STYLE_LATER if row in upcoming else ""
        _draw_classical(rows, row, column.width, drawn.measurement, style)
    for item in placements:
        style = Style(meta={GATE_STEP: item.indices.stop}) + step.fill(item.indices)
        _style_gate(rows, column.width, item, drawn, style)


def _style_gate(
    rows: list[Text], column_width: int, item: _Placement, drawn: _ColumnCells, style: Style
) -> None:
    """Give a gate and its connectors the same click target and highlight."""
    wire_count = len(rows) // ROWS_PER_QUBIT
    barrier = drawn.marks.get(item.rows.start) == "░"
    for wire in range(max(0, item.rows.start), min(wire_count, item.rows.stop)):
        mark = drawn.marks.get(wire, "")
        start = wire * ROWS_PER_QUBIT
        triplet = rows[start : start + ROWS_PER_QUBIT]
        if barrier:
            if mark == "░":
                for row in triplet:
                    _style_cells(row, column_width, 1, style)
            continue
        index = drawn.measurement[2] if drawn.measurement and wire == drawn.measurement[1] else None
        _style_gate_wire(triplet, column_width, item, (wire, mark, index), style)


def _style_gate_wire(
    rows: list[Text], column_width: int, item: _Placement, wire: tuple[int, str, int | None],
    style: Style,
) -> None:
    row, mark, destination = wire
    boxed = bool(mark) and _boxed(mark)
    width = _drawn_width(mark) if boxed else 3
    if mark and set(mark) == {FOLD}:
        width = item.width
    if boxed or row > item.rows.start:
        _style_cells(rows[0], column_width, width, style)
    _style_cells(rows[1], column_width, width, style)
    if boxed or row + 1 < item.rows.stop or destination is not None:
        digits = len(str(destination)) if destination is not None else 0
        _style_cells(rows[2], column_width, max(width, digits), style)


def _style_cells(row: Text, column_width: int, width: int, style: Style) -> None:
    left = len(row) - column_width - 1 + (column_width - width) // 2
    row.stylize(style, left, left + width)


def _segment_spans(columns: list[Column]) -> list[tuple[int, int]]:
    """Return ``(segment, width)`` for each run of neighbouring columns from one segment."""
    spans: list[tuple[int, int]] = []
    for column in columns:
        if spans and spans[-1][0] == column.segment:
            spans[-1] = (column.segment, spans[-1][1] + column.width + 1)
        else:
            spans.append((column.segment, column.width + 1))
    return spans


class Drawn(NamedTuple):
    """A drawn window of a circuit: its rows, and which of the columns it shows."""

    rows: list[Text]
    start: int
    end: int
    total: int


def draw(
    view: ProgramView,
    upto: int,
    width: int,
    target: tuple[int, int] | None = None,
    folded: set[int] | None = None,
) -> list[Text]:
    """Return the circuit as text rows that fit ``width``, with the cursor's column in view."""
    return draw_window(view, upto, width, Options(target, folded)).rows


class Options(NamedTuple):
    """How to draw: a finding's ops to mark, the folded groups, and a scrolled-to column.

    ``first`` is the column the reader scrolled to; None keeps the cursor's
    column near the middle.
    """

    target: tuple[int, int] | None = None
    folded: set[int] | None = None
    first: int | None = None
    severity: Severity = "problem"
    findings: tuple[GateFinding, ...] = ()
    light: bool = False


def draw_window(view: ProgramView, upto: int, width: int, options: Options = Options()) -> Drawn:
    """Return the columns that fit ``width``, around the cursor or from ``options.first``.

    The first row names the function group of each part, the second marks the
    cursor's column with ``▼``, then each qubit has three rows: the tops of
    its boxes, its wire, and their bottoms. Every wire row starts with the
    qubit's name, so the names stay on the left wherever the window is.
    """
    wires = _wire_layout(view)
    columns = _layout(view, wires, options.folded)
    prefix = max((cell_len(label) for label in wires.labels), default=2) + 1
    focus = _cursor_column(columns, upto)
    window = _window(columns, max(focus, 0), max(width - prefix - 4, 8), options.first)
    rows = _wires(wires.labels, prefix)
    marker = Text(" " * (prefix + 2), style="bold")
    findings = options.findings
    if options.target is not None:
        findings += (GateFinding(*options.target, options.severity),)
    step = _Step(upto, findings, options.light)
    for position in range(*window):
        column = columns[position]
        marker.append(_centre("▼" if position == focus else " ", column.width, " ") + " ")
        _draw_column(view, wires, column, rows, step)
    return Drawn(
        [_titles(segments(view), columns, window, prefix, width), marker, *rows],
        *window, len(columns),
    )


def _wires(labels: list[str], prefix: int) -> list[Text]:
    """Return each qubit's three empty rows, its wire row starting with its name."""
    rows = [Text() for _ in range(ROWS_PER_QUBIT * len(labels))]
    for q, label in enumerate(labels):
        rows[3 * q].append(" " * (prefix + 2))
        rows[3 * q + 1].append(" " * (prefix - cell_len(label) - 1) + label + "   ", style="bold")
        rows[3 * q + 2].append(" " * (prefix + 2))
    return rows


def _titles(
    names: list[Segment], columns: list[Column], window: tuple[int, int], prefix: int, width: int
) -> Text:
    """Return the row naming each visible function group and how many columns are hidden.

    The row is cut to ``width`` so it never wraps onto the qubit rows.
    """
    start, end = window
    head = Text(" " * prefix)
    head.append("◀ " if start > 0 else "  ", style="dim")
    for number, span in _segment_spans(columns[start:end]):
        title = names[number].function or ""
        if len(title) > span - 1:
            title = title[: max(span - 2, 0)] + "…" if span > 2 else ""
        head.append(_centre(title, span - 1, " ") + " ", style="dim")
    notes = Text(style="dim")
    if end < len(columns):
        notes.append(f" ▶ {len(columns) - end} more")
    if start > 0:
        notes.append(f"  {start} before")
    # Titles give way first: the notes say what the window hides.
    head.truncate(max(width - len(notes.plain), prefix + 2))
    head.append_text(notes)
    head.truncate(width)
    return head
