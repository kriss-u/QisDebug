"""The cursor and how the stepping keys move it, the same way the window's keys do.

A cursor is a circuit and ``upto``, how many of its instructions have been
applied: 0 is before the first, ``len(ops)`` after the last. The
instruction under the cursor is ``ops[upto - 1]``, and the source line is
that instruction's, unless the cursor stands on a finding's line.

Stepping by line visits **stops**, in circuit order: the end of each run of
instructions one line added, and each finding's own position (a finding's
line may add nothing to the circuit, as a lost ``compose`` does). A finding
stop comes after the instructions that precede it, so at the same ``upto``
the line before it is visited first.
"""

from __future__ import annotations

from typing import Literal, NamedTuple

from pydantic import BaseModel

from ..core.query import FindingStop, OpGroup, OpView

Move = Literal[
    "next",
    "previous",
    "next_line",
    "previous_line",
    "next_function",
    "previous_function",
    "first",
    "last",
]


class Cursor(BaseModel):
    """A position in a run: a circuit, how many instructions are applied, and a finding's line.

    ``line`` (``file:line``) is set only while the cursor stands on a
    finding's stop; otherwise the source line is the last instruction's.
    """

    program: str
    upto: int
    line: str | None = None


class Stop(NamedTuple):
    """A place stepping by line can land: ``upto``, and a finding's line or None."""

    upto: int
    rank: int
    number: int
    line: str | None


def _number(at: str | None) -> int:
    """Return the line number in ``file:line``, or 0."""
    tail = at.rpartition(":")[2] if at else ""
    return int(tail) if tail.isdigit() else 0


def stops(ops: list[OpView], findings: list[FindingStop]) -> list[Stop]:
    """Return every stop of a circuit in order: the start, each line's end, each finding."""
    found = [Stop(0, 0, 0, None)]
    for i, op in enumerate(ops):
        if i + 1 == len(ops) or ops[i + 1].at != op.at:
            found.append(Stop(i + 1, 0, 0, None))
    for finding in findings:
        last = ops[finding.upto - 1].at if finding.upto > 0 else None
        if last != finding.at:
            found.append(Stop(finding.upto, 1, _number(finding.at), finding.at))
    return sorted(set(found))


def step_line(found: list[Stop], at: Cursor, direction: int) -> Cursor:
    """Return the cursor moved to the next (or previous) stop, or unchanged at either end."""
    here = (at.upto, 1, _number(at.line)) if at.line else (at.upto, 0, 0)
    if direction > 0:
        ahead = [s for s in found if (s.upto, s.rank, s.number) > here]
        chosen = ahead[0] if ahead else None
    else:
        behind = [s for s in found if (s.upto, s.rank, s.number) < here]
        chosen = behind[-1] if behind else None
    if chosen is None:
        return at
    return Cursor(program=at.program, upto=chosen.upto, line=chosen.line)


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


def moved(
    ops: list[OpView], groups: list[OpGroup], findings: list[FindingStop], at: Cursor, move: Move
) -> Cursor:
    """Return where ``move`` takes the cursor, kept within the circuit."""
    if move in ("next_line", "previous_line"):
        return step_line(stops(ops, findings), at, 1 if move == "next_line" else -1)
    targets = {
        "next": lambda: at.upto + 1,
        "previous": lambda: at.upto - 1,
        "next_function": lambda: step_function(groups, at.upto, 1),
        "previous_function": lambda: step_function(groups, at.upto, -1),
        "first": lambda: 0,
        "last": lambda: len(ops),
    }
    return Cursor(program=at.program, upto=max(0, min(targets[move](), len(ops))))


def split_at(at: str | None) -> tuple[str, int] | None:
    """Return ``(file, line)`` from an op's ``file:line``, or None if it has no location."""
    if not at or ":" not in at:
        return None
    file, _, line = at.rpartition(":")
    return (file, int(line)) if line.isdigit() else None
