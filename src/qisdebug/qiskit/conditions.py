"""S16: a condition on classical bits that nothing has written yet.

A classical bit starts at 0. An ``if_test``, ``switch`` or ``while_loop``
that comes before the measurement it was meant to read sees that 0 in every
shot, so the same branch runs every time, without an error or a warning.
Nothing is simulated: the circuit is walked in order, keeping the bits
written so far, so this works on dynamic circuits, which the exact checks
skip.

It errs toward silence. Any instruction other than a barrier that names a
classical bit counts as writing it, one bit written is enough for a
condition on several, and inside a loop every bit the loop writes counts as
written, since an earlier turn may have done it.
"""

from __future__ import annotations

from collections.abc import Iterator

from ..core.adapter import Skip
from ..core.checks import CheckContext, CheckResult, Detail, make_finding
from ..core.model import Finding, FindingTarget, Op, Severity, SourceLoc
from . import shadow
from .control_flow import EarlyCondition

STATEMENTS = {"if_else": "if_test", "while_loop": "while_loop", "switch_case": "switch"}


def _candidates(context: CheckContext) -> Iterator[tuple[str, str, SourceLoc | None]]:
    """Yield each circuit that ran or was transpiled, as built: its program, bytes and line."""
    seen: set[str] = set()
    for execution, _, item in context.index.submitted_items():
        program, data = context.built_program(item), context.built_bytes(item)
        if program is not None and data is not None and data not in seen:
            seen.add(data)
            yield program.id, data, execution.at
    for transpile in context.run.transpiles:
        data = transpile.input_b64
        if data is not None and data not in seen:
            seen.add(data)
            yield transpile.input, data, transpile.at


def _bits(bits: list[int]) -> str:
    return f"classical bit{'s' if len(bits) > 1 else ''} {', '.join(str(bit) for bit in bits)}"


def _outcome(found: EarlyCondition) -> str:
    """Say what the condition does in every shot, as far as it is known."""
    if found.holds is None:
        return "so the same branch runs in every shot"
    if found.holds:
        return "so the condition holds in every shot"
    return "so the condition never holds and its body never runs"


def _finding(
    program: str, found: EarlyCondition, ops: dict[int, Op], fallback: SourceLoc | None
) -> Finding:
    op = ops.get(found.position)
    writer = ops.get(found.written_at) if found.written_at is not None else None
    severity: Severity = "warning" if found.written_at is None else "problem"
    if found.written_at is None:
        when = "which nothing in this circuit writes"
        step = "Measure into the bit before the condition, or condition on the bit you measure."
    else:
        line = f", at line {writer.at.line}" if writer and writer.at else ""
        when = f"which is written only later{line}"
        step = "Move the measurement before the condition."
    message = (
        f"this `{STATEMENTS.get(found.name, found.name)}` reads {_bits(found.bits)}, {when}; "
        f"a classical bit starts at 0, {_outcome(found)}"
    )
    detail = Detail(
        next_step=step,
        target=FindingTarget(
            program=program, op_start=found.position, op_end=found.position
        ),
        related=[writer.at] if writer and writer.at else [],
        evidence={
            "clbits": [str(bit) for bit in found.bits],
            "written_later": found.written_at is not None,
        },
    )
    return make_finding("S16", severity, message, op.at if op and op.at else fallback, detail)


def early_condition(context: CheckContext) -> CheckResult:
    """S16: a condition reads classical bits before anything writes them."""
    result = CheckResult()
    for program, data, at in _candidates(context):
        walked = shadow.early_conditions(data)
        if isinstance(walked, Skip):
            result.skipped.append(walked.reason)
            continue
        if not walked.conditions:
            continue
        result.saw(at)
        ops = {op.index: op for op in context.index.resolved_ops(program)}
        result.findings.extend(_finding(program, found, ops, at) for found in walked.early)
    return result


CHECKS = [("S16", early_condition)]
