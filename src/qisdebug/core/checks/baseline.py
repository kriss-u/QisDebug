"""E2: this run against an earlier, known-good run of the same script (the baseline).

``qisdebug run --save-baseline`` keeps a run as the script's baseline;
``qisdebug run --baseline`` (or ``--baseline-run RUN``) compares a new run
with it. Each circuit that ran and produced counts is matched with the
baseline's: by its name when the user gave it one, otherwise by the line
that created it and how many circuits that line had created before. A
matched pair is compared by exact outcome distributions when both can be
simulated, otherwise by a two-sample test on the counts. When they differ,
the finding points at the first gate that differs between the two
circuits, found by aligning their recorded gates.

A circuit whose gates changed but whose outcomes did not (a refactor) is
not a finding.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from .. import stats
from ..compare import align_ops
from ..adapter import Skip
from ..model import Execution, ExecItem, Finding, FindingTarget, Op, SourceLoc
from .base import CheckContext, CheckResult, Detail, Evidence, RunIndex, flat, make_finding

ALPHA = 1e-3
TOLERANCE = 1e-6
# Qiskit names unnamed circuits circuit-<counter>; the counter differs between runs.
GENERATED_NAME = re.compile(r"^circuit-\d+$")


@dataclass
class _Executed:
    """One executed circuit with counts: how it is matched, and what it was built from."""

    key: tuple[object, ...]
    label: str
    execution: Execution
    item: ExecItem
    program: str
    ops: list[Op]


def _executed(context: CheckContext) -> list[_Executed]:
    """Return every executed circuit with counts, keyed for matching across runs."""
    seen: Counter[tuple[object, ...]] = Counter()
    found = []
    for execution, _, item in context.index.measured_items():
        logical = context.index.logical_ops(item)
        if logical is None:
            continue
        program_id, ops = logical
        program = context.index.programs.get(program_id)
        name = program.name if program else None
        made = program.created_at if program else None
        if name and not GENERATED_NAME.match(name):
            base: tuple[object, ...] = ("name", name)
            label = f"'{name}'"
        elif made is not None:
            base = ("line", made.file, made.line)
            label = f"the circuit made at {made.file}:{made.line}"
        else:
            base = ("order",)
            label = "a circuit"
        key = (*base, seen[base])
        seen[base] += 1
        found.append(_Executed(key, label, execution, item, program_id, ops))
    return found


def against_baseline(context: CheckContext) -> CheckResult:
    """E2: circuits whose outcomes differ from the baseline run's."""
    result = CheckResult()
    if context.baseline is None:
        return result
    if context.baseline.run is None:
        result.skipped.append(context.baseline.problem)
        return result
    baseline = CheckContext(
        run=context.baseline.run,
        index=RunIndex(context.baseline.run),
        adapter=context.adapter,
        budget=context.budget,
    )
    earlier = {entry.key: entry for entry in _executed(baseline)}
    unmatched = 0
    for current in _executed(context):
        before = earlier.get(current.key)
        if before is None:
            unmatched += 1
            continue
        difference = _difference(context, baseline, current, before)
        if isinstance(difference, Skip):
            result.skipped.append(difference.reason)
            continue
        result.saw(current.execution.at)
        if difference is not None:
            result.findings.append(_finding(context, current, before, difference))
    if unmatched:
        result.skipped.append(f"{unmatched} circuit(s) had no counterpart in the baseline")
    return result


def _difference(
    context: CheckContext, baseline: CheckContext, current: _Executed, before: _Executed
) -> str | Skip | None:
    """Return how two matched circuits' outcomes differ, None if they agree, or why not compared.

    Exact distributions decide when both can be simulated; otherwise the
    counts are compared with a two-sample test.
    """
    now = context.exact_distribution(
        context.built_bytes(current.item), current.item.parameter_values
    )
    then = baseline.exact_distribution(
        baseline.built_bytes(before.item), before.item.parameter_values
    )
    if isinstance(now, dict) and isinstance(then, dict):
        return _exact_difference(flat(now), flat(then))
    if not current.item.counts or not before.item.counts:
        return Skip(reason=now if isinstance(now, str) else str(then))
    return _counts_difference(flat(current.item.counts), flat(before.item.counts))


def _exact_difference(now: dict[str, float], then: dict[str, float]) -> str | None:
    """Return the total variation distance between two exact distributions, if above tolerance."""
    keys = set(now) | set(then)
    distance = 0.5 * sum(abs(now.get(k, 0.0) - then.get(k, 0.0)) for k in keys)
    return f"exact total variation distance {distance:.3f}" if distance > TOLERANCE else None


def _counts_difference(now: dict[str, float], then: dict[str, float]) -> str | None:
    """Return the two-sample test result when two sets of counts disagree."""
    statistic, dof, p_value = stats.two_sample_g_test(
        {k: int(v) for k, v in now.items()}, {k: int(v) for k, v in then.items()}
    )
    if dof and p_value < ALPHA:
        return f"the counts disagree: G = {statistic:.1f}, p = {p_value:.1e}"
    return None


def _finding(
    context: CheckContext, current: _Executed, before: _Executed, difference: str
) -> Finding:
    """Build the E2 finding, placed at the first gate that differs from the baseline's circuit."""
    changes = align_ops(before.ops, current.ops)
    first = changes[0] if changes else None
    now_op = current.ops[first.b_start] if first and first.b_start < len(current.ops) else None
    then_op = before.ops[first.a_start] if first and first.a_start < len(before.ops) else None
    at: SourceLoc | None = current.execution.at
    message = f"{current.label} gives different outcomes from the baseline run ({difference})"
    label = context.baseline.label if context.baseline else ""
    evidence: dict[str, Evidence] = {"difference": difference, "baseline": label}
    if now_op is not None and now_op.at is not None:
        at = now_op.at
        message += f"; the first gate that differs is {_gate(now_op)} here"
        evidence["gate"] = _gate(now_op)
    elif first is not None:
        message += "; the baseline's circuit has gates this one lacks from here on"
    if then_op is not None:
        then_at = f" at {then_op.at.file}:{then_op.at.line}" if then_op.at else ""
        message += f" (the baseline had {_gate(then_op)}{then_at})"
        evidence["baseline_gate"] = _gate(then_op)
    op_index = first.b_start if first is not None else None
    detail = Detail(
        next_step="Compare this line with the baseline's; if the change is intended, "
        "save a new baseline with `qisdebug run --save-baseline`.",
        target=FindingTarget(program=current.program, op_start=op_index, op_end=op_index),
        related=[loc for loc in (current.execution.at,) if loc and loc != at],
        evidence=evidence,
    )
    return make_finding("E2", "problem", message, at, detail)


def _gate(op: Op) -> str:
    """Return a gate with its qubits (``cx`` on qubits 0, 1), so two of one name differ."""
    qubits = ", ".join(str(q) for q in op.qubits)
    return f"`{op.name}` on qubit{'s' if len(op.qubits) > 1 else ''} {qubits}"


CHECKS = [("E2", against_baseline)]
