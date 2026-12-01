"""Turning a point in the user's code into a point in a recorded circuit.

A point is written ``file:line``, ``file:line#k`` (the k-th time that line
added instructions), ``file:function`` or ``file:function#k`` (after the
k-th call of a function defined in that file), or ``circuit:op`` (a program
id or name, and an op index). :func:`hits` finds every stretch of
instructions a source line added: directly, or through a helper function
called from that line; :func:`function_hits` does the same for a function,
which survives edits that move its lines. The state "after" a hit is the
program's state after the hit's last op.

To simulate a prefix the analyzer needs the circuit's instructions, not just
their names, so :func:`circuit_source` looks for recorded bytes holding that
prefix: an assertion snapshot, an executed or transpiled copy of the same
program, or a copy or binding made from it before more gates were added.
Only if none exists are the recorded ops rebuilt, which works for standard
gates only.
"""

from __future__ import annotations

from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from pydantic import BaseModel

from .checks.base import ALIGNED_DERIVATIONS, RunIndex
from .errors import QisDebugError
from .model import Op, SourceLoc

if TYPE_CHECKING:
    from .adapter import Adapter


class PointError(QisDebugError):
    """A point that does not name anything in the run."""


class Hit(BaseModel):
    """One stretch of a program's ops that a source line added."""

    program: str
    op_start: int
    op_end: int
    iteration: int = 0
    direct: bool = True


class Point(BaseModel):
    """A resolved point: a program, how many of its instructions, and where in the source."""

    program: str
    upto: int
    at: SourceLoc | None = None
    hits: int = 1
    iteration: int = 1


class ParsedAt(BaseModel):
    """The parts of an ``at`` string."""

    file: str | None = None
    line: int | None = None
    function: str | None = None
    iteration: int | None = None
    program: str | None = None
    op: int | None = None


def parse_at(text: str, index: RunIndex) -> ParsedAt:
    """Split ``file:line[#k]``, ``file:function[#k]`` or ``circuit:op``.

    Raise :class:`PointError` if malformed.
    """
    head, colon, tail = text.rpartition(":")
    if not colon or not head:
        raise PointError(f"'{text}' is not file:line, file:function or circuit:op, with #k")
    number, _, iteration = tail.partition("#")
    try:
        repeat = int(iteration) if iteration else None
    except ValueError as error:
        raise PointError(f"'{text}': '#{iteration}' is not a count") from error
    if repeat is not None and repeat < 1:
        raise PointError(f"'{text}': iterations count from 1")
    if _is_function_name(number) and _is_file(head, index):
        return ParsedAt(file=head, function=number, iteration=repeat)
    try:
        value = int(number)
    except ValueError as error:
        raise PointError(
            f"'{text}': '{number}' is not a line number, function name or op number"
        ) from error
    if _is_file(head, index):
        return ParsedAt(file=head, line=value, iteration=repeat)
    program = program_by_ref(index, head)
    return ParsedAt(program=program, op=value)


def _is_function_name(text: str) -> bool:
    """Return whether ``text`` is a function name, plain or dotted (``Grover.oracle``)."""
    return bool(text) and all(part.isidentifier() for part in text.split("."))


def _is_file(head: str, index: RunIndex) -> bool:
    if head.endswith(".py") or "/" in head or "\\" in head:
        return True
    return not any(head in (p.id, p.name) for p in index.programs.values())


def program_by_ref(index: RunIndex, ref: str) -> str:
    """Return the id of the program whose id or name is ``ref``."""
    if ref in index.programs:
        return ref
    named = [p.id for p in index.run.programs if p.name == ref]
    if not named:
        raise PointError(f"no circuit named or numbered '{ref}' in this run")
    if len(named) > 1:
        ids = ", ".join(named)
        raise PointError(f"{len(named)} circuits are named '{ref}'; use one of their ids: {ids}")
    return named[0]


def same_file(recorded: str, given: str) -> bool:
    """Return whether a recorded path and a user-given path name the same file."""
    a = PurePosixPath(recorded.replace("\\", "/"))
    b = PurePosixPath(given.replace("\\", "/"))
    if a == b:
        return True
    shorter, longer = sorted((a.parts, b.parts), key=len)
    return len(shorter) > 0 and longer[-len(shorter) :] == shorter


def _matches(loc: SourceLoc | None, file: str, line: int) -> bool:
    return loc is not None and loc.line == line and same_file(loc.file, file)


def hits(index: RunIndex, file: str, line: int) -> list[Hit]:
    """Return every stretch of ops ``file:line`` added, oldest first, numbered from 1.

    Ops count when the line is where they were appended, or a caller of the
    function that appended them. A new stretch starts at an op the line did
    not add, and at each new call made on the line itself (so each turn of
    a loop on one line is its own hit). Calls inside a helper called once
    from the line form one hit.
    """
    found: list[tuple[int, Hit]] = []
    for program, ops in index.ops.items():
        current: Hit | None = None
        last_call = -1
        first_call = 0
        for op in ops:
            direct = _matches(op.at, file, line)
            through = not direct and any(_matches(c, file, line) for c in op.callers)
            if not (direct or through):
                current = None
                continue
            if current is None or current.direct != direct or (direct and op.call != last_call):
                current = Hit(program=program, op_start=op.index, op_end=op.index, direct=direct)
                first_call = op.call
                found.append((first_call, current))
            current.op_end = op.index
            last_call = op.call
    found.sort(key=lambda pair: (pair[0], pair[1].op_start))
    return [hit.model_copy(update={"iteration": n}) for n, (_, hit) in enumerate(found, 1)]


def _function_frame(op: Op, file: str, function: str) -> int | None:
    """Return where ``function`` of ``file`` sits in the op's frames (0 is the op's own line)."""
    frames = [op.at, *op.callers] if op.at is not None else []
    for position, loc in enumerate(frames):
        if loc is None or not same_file(loc.file, file):
            continue
        if loc.function == function or loc.function.endswith(f".{function}"):
            return position
    return None


def function_hits(index: RunIndex, file: str, function: str) -> list[Hit]:
    """Return every stretch of ops a call of ``function`` added, oldest first, numbered from 1.

    Ops count when they were appended inside the function or inside a helper
    it called. Calls are told apart by where the function was called from:
    a stretch ends at an op the function did not add and when that call site
    changes. Calls made back to back from one line (a loop calling it again
    and again) cannot be told apart and form one stretch, as they do for a
    line.
    """
    found: list[tuple[int, Hit]] = []
    for program, ops in index.ops.items():
        current: Hit | None = None
        site: tuple[str, int] | None = None
        for op in ops:
            position = _function_frame(op, file, function)
            if position is None:
                current = None
                continue
            outer = op.callers[position] if position < len(op.callers) else None
            here = (outer.file, outer.line) if outer is not None else None
            if current is None or here != site:
                current = Hit(
                    program=program, op_start=op.index, op_end=op.index, direct=position == 0
                )
                found.append((op.call, current))
            current.op_end = op.index
            site = here
    found.sort(key=lambda pair: (pair[0], pair[1].op_start))
    return [hit.model_copy(update={"iteration": n}) for n, (_, hit) in enumerate(found, 1)]


def resolve(index: RunIndex, text: str, program: str | None = None) -> Point:
    """Resolve an ``at`` string to the program prefix it names."""
    parsed = parse_at(text, index)
    if parsed.program is not None and parsed.op is not None:
        ops = index.ops.get(parsed.program, [])
        chosen = next((op for op in ops if op.index == parsed.op), None)
        if chosen is None:
            raise PointError(f"circuit '{parsed.program}' has no op {parsed.op}")
        return Point(program=parsed.program, upto=parsed.op + 1, at=chosen.at)
    if parsed.file is None or (parsed.line is None and parsed.function is None):
        raise PointError(f"'{text}' names neither a source line, a function nor an op")
    if parsed.function is not None:
        name = f"{parsed.file}:{parsed.function}"
        found = function_hits(index, parsed.file, parsed.function)
    else:
        name = f"{parsed.file}:{parsed.line}"
        found = hits(index, parsed.file, parsed.line or 0)
    if program is not None:
        wanted = program_by_ref(index, program)
        found = [hit for hit in found if hit.program == wanted]
    if not found:
        raise PointError(f"no recorded instructions came from {name}")
    if parsed.iteration is not None:
        if parsed.iteration > len(found):
            raise PointError(f"{name} added instructions {len(found)} time(s)")
        hit = found[parsed.iteration - 1]
    else:
        hit = found[-1]
    if parsed.function is not None:
        at = _function_at(index, hit, parsed.file, parsed.function)
    else:
        at = _recorded_at(index, hit.program, hit.op_end, (parsed.file, parsed.line or 0))
    return Point(
        program=hit.program, upto=hit.op_end + 1, at=at, hits=len(found), iteration=hit.iteration
    )


def _function_at(index: RunIndex, hit: Hit, file: str, function: str) -> SourceLoc:
    """Return the function's own line behind the hit's last op: where the state is read."""
    op = next((o for o in index.ops.get(hit.program, []) if o.index == hit.op_end), None)
    if op is not None and op.at is not None:
        position = _function_frame(op, file, function)
        if position is not None:
            return [op.at, *op.callers][position]
    return SourceLoc(file=file, line=0, function=function)


def _recorded_at(index: RunIndex, program: str, op_index: int, where: tuple[str, int]) -> SourceLoc:
    """Return the recorded location of line ``where`` behind an op, with its function and hash.

    The line is the op's own, or one of its callers' when it called a
    helper that added the op; a bare location is the fallback.
    """
    op = next((o for o in index.ops.get(program, []) if o.index == op_index), None)
    recorded = [op.at, *op.callers] if op is not None and op.at is not None else []
    return next(
        (loc for loc in recorded if (loc.file, loc.line) == where),
        SourceLoc(file=where[0], line=where[1], function=""),
    )


def circuit_source(index: RunIndex, adapter: Adapter, program: str, upto: int) -> str | None:
    """Return recorded bytes of ``program`` that hold at least its first ``upto`` instructions.

    The bytes may hold more; the caller truncates them. Returns None when
    no such bytes were recorded and the ops cannot be rebuilt.
    """
    for candidate in _candidates(index, program, upto):
        length = adapter.circuit_length(candidate)
        if isinstance(length, int) and length >= upto:
            return candidate
    ops: list[Op] = [op for op in index.resolved_ops(program) if op.index < upto]
    record = index.programs.get(program)
    if record is None or len(ops) != upto:
        return None
    rebuilt = adapter.rebuild(ops, record.num_qubits, record.num_clbits)
    return rebuilt if isinstance(rebuilt, str) else None


def _candidates(index: RunIndex, program: str, upto: int) -> list[str]:
    """Return bytes recorded for ``program``, then for aligned copies made late enough."""
    own = bytes_of(index, program)
    aligned = [
        data
        for edge in index.children.get(program, [])
        if edge.via in ALIGNED_DERIVATIONS and edge.parent_version >= upto
        for data in bytes_of(index, edge.child)
    ]
    return own + aligned


def bytes_of(index: RunIndex, program: str) -> list[str]:
    """Return every recorded copy of ``program``'s circuit bytes (assertions, runs, transpiles)."""
    run = index.run
    found = [a.circuit_b64 for a in run.assertions if a.program == program and a.circuit_b64]
    found += [
        item.circuit_b64
        for execution in run.executions
        for item in execution.items
        if item.program == program and item.circuit_b64
    ]
    found += [t.input_b64 for t in run.transpiles if t.input == program and t.input_b64]
    found += [t.output_b64 for t in run.transpiles if t.output == program and t.output_b64]
    return found
