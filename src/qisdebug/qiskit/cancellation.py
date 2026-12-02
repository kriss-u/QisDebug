"""S10: adjacent gates on the same qubits whose product is the identity, so they do nothing.

``h`` twice, ``cx`` twice, ``s`` four times, ``t`` eight times, ``rz(a)``
then ``rz(-a)``, a gate then its inverse: whenever the matrices multiply to
the identity up to a global phase, the gates cancel exactly, whatever the
state. Two pieces of code doing the same job (a helper that prepares
``|+⟩`` and a caller that applies ``h`` again), a duplicated line, or an
off-by-one loop are the usual causes.

Only circuits that ran on an ideal simulator are examined, as built: on a
noisy backend gates that cancel still add noise, which can be the point
(noise scaling, idling), and the transpiler's output is its own business.
``id`` and zero-angle rotations are never reported, since each is the
identity by itself and states an intent of its own.

A loop seam is not reported: a block repeated by a loop (Grover
iterations, Trotter steps, an oracle between ``x`` gates) often ends with
the gate the next repeat starts with. Two gates are at a seam when, in the
first function both came through, the second was added from an earlier
line than the first, or from the same line by another call that added a
whole block of instructions.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator

from ..core.adapter import Instruction, Skip
from ..core.checks import CheckContext, CheckResult, Detail, make_finding
from ..core.model import Execution, ExecItem, Finding, FindingTarget, Op, SourceLoc
from . import shadow


def _ideal_runs(context: CheckContext) -> Iterator[tuple[Execution, ExecItem, str]]:
    """Yield each circuit that ran on an ideal simulator, as built, once."""
    seen: set[str] = set()
    for execution, _, item in context.index.submitted_items():
        data = context.built_bytes(item)
        if data is None or data in seen or not execution.backend.ideal:
            continue
        seen.add(data)
        yield execution, item, data


def _chain(op: Op) -> list[SourceLoc]:
    """Return the user frames an op was added through, outermost first."""
    assert op.at is not None
    return [*reversed(op.callers), op.at]


def _at_seam(first: Op | None, second: Op | None, sizes: Counter[int]) -> bool:
    """Return whether ``second`` was added by a later repeat of a block that added ``first``."""
    if first is None or second is None or first.at is None or second.at is None:
        return False
    for outer, inner in zip(_chain(first), _chain(second)):
        if (outer.file, outer.function) != (inner.file, inner.function):
            return False
        if outer.line != inner.line:
            return inner.line < outer.line
    if len(first.callers) != len(second.callers) or first.call == second.call:
        return False
    return sizes[first.call] > 1 or sizes[second.call] > 1


def _where(loc: SourceLoc, home: SourceLoc | None) -> str:
    """Return ``line 12``, or ``file.py:12`` for a line in another file than ``home``."""
    if home is not None and loc.file == home.file:
        return f"line {loc.line}"
    return f"{loc.file}:{loc.line}"


def _lines(places: list[SourceLoc], home: SourceLoc | None) -> str:
    """Return distinct places as ``lines 12, 14``, with lines in other files as ``file.py:3``."""
    local = [loc.line for loc in places if home is not None and loc.file == home.file]
    others = [_where(loc, home) for loc in places if home is None or loc.file != home.file]
    numbers = list(dict.fromkeys(local))
    named = list(dict.fromkeys(others))
    if numbers:
        word = "line" if len(numbers) == 1 else "lines"
        named.insert(0, f"{word} {', '.join(map(str, numbers))}")
    return ", ".join(named)


def _gates(names: list[str]) -> str:
    """Return ``names`` grouped in order of first use, as ```s` ×4, `t```."""
    counts = Counter(names)
    return ", ".join(
        f"`{name}` ×{counts[name]}" if counts[name] > 1 else f"`{name}`" for name in counts
    )


def _pair(names: list[str], places: list[SourceLoc], home: SourceLoc | None) -> str:
    """Return how two cancelling gates are named in the message, with their lines if known."""
    if len(places) != 2:
        return f"`{names[0]}` and `{names[1]}`"
    first, second = (_where(loc, home) for loc in places)
    if first == second:
        return f"`{names[0]}` and `{names[1]}`, both at {first}"
    return f"`{names[0]}` at {first} and `{names[1]}` at {second}"


def _finding(
    program: str,
    stretch: list[int],
    instructions: list[Instruction],
    ops: list[Op | None],
    fallback: SourceLoc | None,
) -> Finding:
    """Return the S10 finding for the gates at ``stretch``."""
    names = [instructions[p].name for p in stretch]
    qubits = sorted(set(instructions[stretch[0]].qubits))
    where = f"qubit {qubits[0]}" if len(qubits) == 1 else f"qubits {', '.join(map(str, qubits))}"
    places = [op.at for op in ops if op is not None and op.at is not None]
    at = places[0] if places else fallback
    if len(stretch) == 2:
        message = (
            f"{_pair(names, places, at)} on {where} cancel out: together they are the "
            "identity up to a global phase, so they do nothing"
        )
    else:
        on_lines = f", {_lines(places, at)}" if places else ""
        message = (
            f"{len(stretch)} adjacent gates on {where} ({_gates(names)}{on_lines}) multiply "
            "to the identity up to a global phase, so together they do nothing"
        )
    first = (at.file, at.line) if at is not None else None
    related = {(loc.file, loc.line): loc for loc in places if (loc.file, loc.line) != first}
    detail = Detail(
        next_step="Remove them, or check whether one was meant to be another gate or to act "
        "on other qubits. If they are there on purpose, add `# qisdebug: ignore[S10]` to "
        "the line.",
        target=FindingTarget(program=program, op_start=stretch[0], op_end=stretch[-1]),
        related=list(related.values()),
        evidence={"gates": len(stretch), "qubits": [str(q) for q in qubits]},
    )
    return make_finding("S10", "warning", message, at, detail)


def cancelling_gates(context: CheckContext) -> CheckResult:
    """S10: adjacent gates on the same qubits multiply to the identity, so they do nothing."""
    result = CheckResult()
    for execution, item, data in _ideal_runs(context):
        result.saw(execution.at)
        stretches = shadow.cancelling_stretches(data)
        if isinstance(stretches, Skip):
            result.skipped.append(stretches.reason)
            continue
        instructions = context.adapter.instructions(data)
        if isinstance(instructions, Skip):
            result.skipped.append(instructions.reason)
            continue
        logical = context.index.logical_ops(item)
        program, recorded = logical if logical is not None else (item.program or "", [])
        by_index = {op.index: op for op in recorded}
        sizes = Counter(op.call for op in recorded)
        for stretch in stretches:
            ops = [by_index.get(position) for position in stretch]
            if any(_at_seam(a, b, sizes) for a, b in zip(ops, ops[1:])):
                continue
            result.findings.append(_finding(program, stretch, instructions, ops, execution.at))
    return result


CHECKS = [("S10", cancelling_gates)]
