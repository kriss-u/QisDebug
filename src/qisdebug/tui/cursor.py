"""The cursor and how the stepping keys move it, the same way the window's keys do.

A cursor is a circuit and ``upto``, how many of its instructions have been
applied: 0 is before the first, ``len(ops)`` after the last. The
instruction under the cursor is ``ops[upto - 1]``.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel

from ..core.query import OpGroup, OpView

Move = Literal["next", "previous", "next_line", "previous_line", "next_function",
               "previous_function", "first", "last"]


class Cursor(BaseModel):
    """A position in a run: a circuit and how many of its instructions are applied."""

    program: str
    upto: int


def step_line(ops: list[OpView], upto: int, direction: int) -> int:
    """Return ``upto`` after moving to the end of the next (or start of this) source line's ops."""
    i = upto - 1
    if direction > 0:
        j = i + 1
        while j < len(ops) and i >= 0 and ops[j].at == ops[i].at:
            j += 1
        if j >= len(ops):
            return len(ops)
        while j + 1 < len(ops) and ops[j + 1].at == ops[j].at:
            j += 1
        return j + 1
    if i < 0:
        return 0
    start = i
    while start > 0 and ops[start - 1].at == ops[i].at:
        start -= 1
    return start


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


def moved(ops: list[OpView], groups: list[OpGroup], upto: int, move: Move) -> int:
    """Return where ``move`` takes a cursor at ``upto``, kept within the circuit."""
    targets = {
        "next": lambda: upto + 1,
        "previous": lambda: upto - 1,
        "next_line": lambda: step_line(ops, upto, 1),
        "previous_line": lambda: step_line(ops, upto, -1),
        "next_function": lambda: step_function(groups, upto, 1),
        "previous_function": lambda: step_function(groups, upto, -1),
        "first": lambda: 0,
        "last": lambda: len(ops),
    }
    return max(0, min(targets[move](), len(ops)))


def split_at(at: str | None) -> tuple[str, int] | None:
    """Return ``(file, line)`` from an op's ``file:line``, or None if it has no location."""
    if not at or ":" not in at:
        return None
    file, _, line = at.rpartition(":")
    return (file, int(line)) if line.isdigit() else None
