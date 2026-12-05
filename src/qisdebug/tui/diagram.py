"""A circuit drawn in text from its recorded instructions, around the cursor.

The layout follows the window's: instructions are packed into columns
within each function group (a run of instructions added by one function),
never across groups, so a group can be folded into a single block. Each
column is as early as the qubits it spans allow. Only the columns that fit
the given width are drawn, chosen so the cursor's column is visible.

Each qubit takes three rows, so a gate is a box around its label (the
box's top, the wire through its middle, its bottom); controls, targets of a
CX, swaps and barriers are single marks on the wire. Instructions already
applied are drawn normally, later ones dimmed, the one under the cursor
reversed and those a finding points at in red. Only labels take those
styles: box lines stay the colour of the wire.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import NamedTuple

from rich.cells import cell_len
from rich.text import Text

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
STYLE_DONE = ""
STYLE_LATER = "dim"
STYLE_CURSOR = "reverse bold"
STYLE_FINDING = "bold red"
ROWS_PER_QUBIT = 3
# Marks drawn on the wire itself; anything else is a label drawn in a box.
MARKS = frozenset({"■", "⊕", "×", "░"})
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
    """Return a controlled gate's cells: ``■`` on each control, the base gate on the targets."""
    drawn = {q: "■" for q in op.qubits[:controls]}
    if op.name.startswith(("mc", "c3", "c4")):
        base = op.name.lstrip("mc0123456789")
    elif op.name[:controls] == "c" * controls:
        base = op.name[controls:]
    else:
        base = op.name.lstrip("cm")
    for q in op.qubits[controls:]:
        if base in NOT_TARGETS:
            drawn[q] = "⊕"
        elif base == "z" and not op.params:
            drawn[q] = "■"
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
        column.width = max(
            (
                _drawn_width(text)
                for i in column.ops
                for text in cells(view.ops[i], view.bindings).values()
            ),
            default=3,
        )
    return packed


def _boxed(text: str) -> bool:
    """Return whether ``text`` is drawn in a box (a label) rather than as a mark on the wire."""
    return text not in MARKS and set(text) != {FOLD}


def _drawn_width(text: str) -> int:
    """Return the cells ``text`` needs: a box adds a border and a space on each side."""
    return len(text) + 4 if _boxed(text) else len(text) + 2


def _style(indices: list[int], upto: int, target: tuple[int, int] | None) -> str:
    """Return the style for instructions ``indices`` given the cursor and a finding's range."""
    in_target = target is not None and any(target[0] <= i <= target[1] for i in indices)
    if upto - 1 in indices:
        return f"{STYLE_CURSOR} red" if in_target else STYLE_CURSOR
    if in_target:
        return STYLE_FINDING
    return STYLE_DONE if max(indices) < upto else STYLE_LATER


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

    The padding gets ``styles[1]`` (the plain wire's), so a highlighted gate
    in a wide column stays the size of its label instead of filling it.
    """
    left = (width - len(glyph)) // 2
    row.append(pad * left, style=styles[1])
    row.append(glyph, style=styles[0])
    row.append(pad * (width - len(glyph) - left), style=styles[1])


class _ColumnCells(NamedTuple):
    marks: dict[int, str]
    links: set[int]
    measurement: tuple[int, int, int] | None = None


def _column_cells(view: ProgramView, wires: Wires, column: Column) -> _ColumnCells:
    """Return what ``column`` draws per qubit, and the qubits whose link goes on to the next.

    ``q`` in the links means a vertical line joins qubit ``q`` to ``q + 1``.
    """
    marks: dict[int, str] = {}
    links: set[int] = set()
    if column.folded is not None:
        touched = sorted({q for i in column.ops for q in view.ops[i].qubits}) or [0]
        for q in range(touched[0], touched[-1] + 1):
            marks[q] = column.folded if q == touched[0] else FOLD * (column.width - 4)
        links.update(range(touched[0], touched[-1]))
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


class _Look(NamedTuple):
    """The styles of one column: its labels, its wire and box lines, and its links."""

    label: str
    wire: str
    link: str


class _WireCell(NamedTuple):
    mark: str | None
    up: bool
    down: bool
    double: bool


def _box_edges(text: str, up: bool, down: bool, double: bool = False) -> tuple[str, str]:
    """Return a box's top and bottom around ``text``, with ``┴``/``┬`` where a link meets it."""
    inner = len(text) + 2
    middle = inner // 2

    def edge(left: str, right: str, joined: bool, joint: str) -> str:
        line = "─" * middle + (joint if joined else "─") + "─" * (inner - middle - 1)
        return left + line + right

    return edge("┌", "┐", up, "┴"), edge("└", "┘", down, "╥" if double else "┬")


def _draw_qubit(rows: list[Text], q: int, width: int, cell: _WireCell, look: _Look) -> None:
    """Append one column's three rows for qubit ``q``: what is on it, and links above and below."""
    mark, up, down, double = cell
    top, wire, bottom = rows[3 * q : 3 * q + 3]
    if mark is not None and _boxed(mark):
        edges = _box_edges(mark, up, down, double)
        _put(top, edges[0], width, " ", (look.wire, ""))
        left = (width - len(mark) - 4) // 2
        wire.append(WIRE * left + "┤", style=look.wire)
        wire.append(f" {mark} ", style=look.label)
        wire.append("├" + WIRE * (width - len(mark) - 4 - left), style=look.wire)
        _put(bottom, edges[1], width, " ", (look.wire, ""))
    else:
        if mark is not None:
            _put(wire, mark, width, WIRE, (look.label, look.wire))
        elif up and down:
            _put(wire, "╫" if double else "┼", width, WIRE, (look.link, look.wire))
        else:
            wire.append(WIRE * width, style=look.wire)
        through = "░" if mark == "░" else ("║" if double else "│")
        _put(top, through if up or mark == "░" else " ", width, " ", (look.link, ""))
        _put(bottom, through if down or mark == "░" else " ", width, " ", (look.link, ""))
    wire.append(WIRE, style=look.wire)
    top.append(" ")
    bottom.append(" ")


def _draw_classical(
    rows: list[Text], row: int, width: int, measurement: tuple[int, int, int] | None, look: _Look
) -> None:
    top, wire, bottom = rows[3 * row : 3 * row + 3]
    destination = measurement[1] if measurement else -1
    _put(top, "║" if row <= destination else " ", width, " ", (look.link, ""))
    glyph = "╩" if row == destination else ("╬" if row < destination else CLASSICAL_WIRE)
    _put(wire, glyph, width, CLASSICAL_WIRE, (look.link, look.wire))
    if measurement is not None and row == destination:
        tail = str(measurement[2])
    else:
        tail = "║" if row < destination else " "
    _put(bottom, tail, width, " ", (look.label, ""))
    top.append(" ")
    wire.append(CLASSICAL_WIRE, style=look.wire)
    bottom.append(" ")


def _draw_column(
    view: ProgramView, wires: Wires, column: Column, rows: list[Text], style: str
) -> None:
    """Append ``column`` to the quantum and classical wires."""
    marks, links, measurement = _column_cells(view, wires, column)
    wire = STYLE_LATER if style == STYLE_LATER else ""
    look = _Look(style, wire, style.replace("reverse", "").strip())
    source = measurement[0] if measurement else view.program.num_qubits
    for q in range(view.program.num_qubits):
        cell = _WireCell(
            marks.get(q), q - 1 in links or q > source, q in links or q >= source, q >= source
        )
        _draw_qubit(rows, q, column.width, cell, look)
    for row in range(view.program.num_qubits, len(wires.labels)):
        _draw_classical(rows, row, column.width, measurement, look)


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
    start, end = _window(columns, max(focus, 0), max(width - prefix - 4, 8), options.first)
    rows = _wires(wires.labels, prefix)
    marker = Text(" " * (prefix + 2), style="bold")
    for position in range(start, end):
        column = columns[position]
        marker.append(_centre("▼" if position == focus else " ", column.width, " ") + " ")
        _draw_column(view, wires, column, rows, _style(column.ops, upto, options.target))
    head = _titles(segments(view), columns, (start, end), prefix, width)
    return Drawn([head, marker, *rows], start, end, len(columns))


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
