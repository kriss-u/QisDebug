"""The cursor and how the stepping keys move it, the same way the window's keys do.

A cursor is a circuit and ``upto``, how many of its instructions have been
applied: 0 is before the first, ``len(ops)`` after the last. The
instruction under the cursor is ``ops[upto - 1]``, and the source line is
that instruction's, unless the cursor stands on a finding's line (a line
that may add nothing to the circuit, as a lost ``compose`` does).

← → and ``[`` ``]`` step within the cursor's circuit (by instruction and by
function). ↑ ↓ go through the source file's clickable lines instead; the
app does that, since it needs the source pane.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from ..core.query import OpGroup, ProgramView
from .diagram import segments

Move = Literal["next", "previous", "next_function", "previous_function", "first", "last"]


class Cursor(BaseModel):
    """A position in a run: a circuit, how many instructions are applied, and a finding's line.

    ``line`` (``file:line``) is set only while the cursor stands on a
    finding's stop; otherwise the source line is the last instruction's.
    """

    program: str
    upto: int
    line: str | None = None


def step_function(groups: list[OpGroup], upto: int, direction: int) -> int:
    """Return ``upto`` after moving to the end of the next (or previous) function group."""
    i = upto - 1
    index = next((g for g, group in enumerate(groups) if group.op_start <= i <= group.op_end), -1)
    if direction > 0:
        following = index + 1
        return groups[following].op_end + 1 if following < len(groups) else upto
    if index <= 0:
        return 0
    return groups[index - 1].op_end + 1


def _step_instruction(view: ProgramView, upto: int, direction: int, folded: set[int]) -> int:
    """Step between visible items, using a folded group's end to inspect it."""
    groups = [group for number, group in enumerate(segments(view)) if number in folded]
    current = next((g for g in groups if g.op_start <= upto - 1 <= g.op_end), None)
    if direction < 0:
        return current.op_start if current else upto - 1
    next_op = current.op_end + 1 if current else upto
    following = next((g for g in groups if g.op_start <= next_op <= g.op_end), None)
    return following.op_end + 1 if following else next_op + 1


def moved(view: ProgramView, upto: int, move: Move, folded: set[int] | None = None) -> int:
    """Return where ``move`` takes a cursor at ``upto``, kept within the circuit."""
    targets = {
        "next": lambda: _step_instruction(view, upto, 1, folded) if folded else upto + 1,
        "previous": lambda: _step_instruction(view, upto, -1, folded) if folded else upto - 1,
        "next_function": lambda: step_function(view.groups, upto, 1),
        "previous_function": lambda: step_function(view.groups, upto, -1),
        "first": lambda: 0,
        "last": lambda: len(view.ops),
    }
    return max(0, min(targets[move](), len(view.ops)))


def split_at(at: str | None) -> tuple[str, int] | None:
    """Return ``(file, line)`` from an op's ``file:line``, or None if it has no location."""
    if not at or ":" not in at:
        return None
    file, _, line = at.rpartition(":")
    return (file, int(line)) if line.isdigit() else None
