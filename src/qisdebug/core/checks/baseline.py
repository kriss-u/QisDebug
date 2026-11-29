"""E2: this run against an earlier, known-good run of the same script (the baseline).

``qisdebug run --save-baseline`` keeps a run as the script's baseline;
``qisdebug run --baseline`` (or ``--baseline-run RUN``) compares a new run
with it. Each circuit that ran and produced counts is matched with the
baseline's: by its name when the user gave it one, otherwise by the line
that created it and how many circuits that line had created before. A
matched pair is compared by exact outcome distributions when both can be
simulated, otherwise by a two-sample test on the counts.

When they differ, the finding points where the two circuits' states part.
Their recorded gates are aligned, and both are simulated to the end of
each aligned stretch: a changed stretch after which the states still agree
(a refactor) is passed over, and the finding goes to the stretch after
which they stop agreeing for good. When the states cannot be simulated (too
large, unbound parameters, the difference lies after a measurement), it
goes to the first gate that differs.

A circuit whose gates changed but whose outcomes did not (a refactor) is
not a finding.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass

from .. import stats
from ..adapter import Amplitudes, Skip
from ..compare import align_ops, compare_states
from ..model import ComparedWith, Execution, ExecItem, Finding, FindingTarget, Op, SourceLoc
from .base import (
    CheckContext,
    CheckResult,
    Detail,
    Evidence,
    RunIndex,
    flat,
    make_finding,
)

ALPHA = 1e-3
TOLERANCE = 1e-6
# Qiskit names unnamed circuits circuit-<counter>; the counter differs between runs.
GENERATED_NAME = re.compile(r"^circuit-\d+$")
NOT_UNITARY = frozenset({"measure", "reset"})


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
            result.findings.append(_finding((context, baseline), current, before, difference))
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


@dataclass
class _Stretch:
    """An aligned stretch of the two gate lists: baseline ``a_start:a_end``, this ``b_start:b_end``.

    ``same`` stretches hold the same gates on the same qubits (their
    angles may still differ); the others were inserted, removed or replaced.
    """

    a_start: int
    a_end: int
    b_start: int
    b_end: int
    same: bool


def _stretches(before: list[Op], now: list[Op]) -> list[_Stretch]:
    """Return the aligned stretches of two gate lists, split at the first measurement or reset.

    The states can be compared only before a measurement, so a stretch of
    equal gates that runs past one is cut there.
    """
    found: list[_Stretch] = []
    a = b = 0
    changes = align_ops(before, now)
    for change in [*changes, None]:
        a_end = change.a_start if change else len(before)
        cut = next((i for i in range(a, a_end) if before[i].name in NOT_UNITARY), a_end)
        for start, end in ((a, cut), (cut, a_end)):
            if end > start:
                found.append(_Stretch(start, end, b + start - a, b + end - a, same=True))
        if change is not None:
            found.append(
                _Stretch(
                    change.a_start,
                    change.a_end,
                    change.b_start,
                    change.b_end,
                    same=False,
                )
            )
            a, b = change.a_end, change.b_end
    return found


@dataclass
class _Place:
    """Where two matched circuits part: a position in each gate list, and how it was found.

    ``removed`` means this circuit lacks the baseline's gates there;
    ``by_state`` that simulating both found it, not only comparing gates.
    """

    then: int
    now: int
    removed: bool
    by_state: bool


def _differs(stretch: _Stretch, before: list[Op], now: list[Op], by_state: bool) -> _Place | None:
    """Return the first place in ``stretch`` whose gates differ, if any do."""
    if not stretch.same:
        removed = stretch.b_start == stretch.b_end
        return _Place(stretch.a_start, stretch.b_start, removed, by_state)
    for offset in range(stretch.a_end - stretch.a_start):
        if before[stretch.a_start + offset].params != now[stretch.b_start + offset].params:
            return _Place(stretch.a_start + offset, stretch.b_start + offset, False, by_state)
    return None


def _simulable(
    context: CheckContext, baseline: CheckContext, pair: tuple[_Executed, _Executed]
) -> tuple[str, str] | None:
    """Return both circuits' bytes, if each holds exactly its recorded gates."""
    current, before = pair
    now_b64 = context.built_bytes(current.item)
    then_b64 = baseline.built_bytes(before.item)
    if now_b64 is None or then_b64 is None:
        return None
    if context.adapter.circuit_length(now_b64) != len(current.ops):
        return None
    if baseline.adapter.circuit_length(then_b64) != len(before.ops):
        return None
    return now_b64, then_b64


def _parting(
    context: CheckContext,
    baseline: CheckContext,
    pair: tuple[_Executed, _Executed],
    stretches: list[_Stretch],
) -> int | None:
    """Return the stretch after which the states stop agreeing for good, or None if unknown.

    None also when the states agree as far as both could be simulated (the
    difference comes after a measurement, where states are not compared).
    """
    circuits = _simulable(context, baseline, pair)
    if circuits is None:
        return None
    now_b64, then_b64 = circuits
    now: tuple[int, Amplitudes] | None = None
    then: tuple[int, Amplitudes] | None = None
    agreed, reached = -1, -1
    for index, stretch in enumerate(stretches):
        stepped_then = baseline.adapter.evolve(
            then_b64, then, stretch.a_end, baseline.budget, lambda: True
        )
        stepped_now = context.adapter.evolve(
            now_b64, now, stretch.b_end, context.budget, lambda: True
        )
        if isinstance(stepped_then, Skip) or isinstance(stepped_now, Skip):
            break
        if len(stepped_then.amplitudes) != len(stepped_now.amplitudes):
            return None
        then = (stepped_then.reached, stepped_then.amplitudes)
        now = (stepped_now.reached, stepped_now.amplitudes)
        reached = index
        if compare_states(stepped_then.amplitudes, stepped_now.amplitudes).matched:
            agreed = index
    return agreed + 1 if agreed < reached else None


def _placement(
    context: CheckContext, baseline: CheckContext, current: _Executed, before: _Executed
) -> _Place | None:
    """Return where this circuit parts from the baseline's, by state if it can be simulated."""
    stretches = _stretches(before.ops, current.ops)
    parting = _parting(context, baseline, (current, before), stretches)
    if parting is not None:
        stretch = stretches[parting]
        return _differs(stretch, before.ops, current.ops, True) or _Place(
            stretch.a_start, stretch.b_start, False, True
        )
    return next(
        (
            place
            for stretch in stretches
            if (place := _differs(stretch, before.ops, current.ops, False)) is not None
        ),
        None,
    )


def _finding(
    contexts: tuple[CheckContext, CheckContext],
    current: _Executed,
    before: _Executed,
    difference: str,
) -> Finding:
    """Build the E2 finding, placed where this circuit's state parts from the baseline's."""
    context, baseline = contexts
    place = _placement(context, baseline, current, before)
    evidence: dict[str, Evidence] = {
        "difference": difference,
        "baseline": context.baseline.label if context.baseline else "",
        "placed_by": "state" if place and place.by_state else "gates",
    }
    at, where = _where(place, current, before, evidence)
    op_index = place.now if place else None
    detail = Detail(
        next_step="Compare this line with the baseline's; if the change is intended, "
        "save a new baseline with `qisdebug run --save-baseline`.",
        target=FindingTarget(
            program=current.program,
            op_start=op_index,
            op_end=op_index,
            compared_with=ComparedWith(
                label="baseline",
                program=before.program,
                run=context.baseline.path if context.baseline else None,
                length=len(before.ops),
                own_length=len(current.ops),
                op=place.then if place else None,
            ),
        ),
        related=[loc for loc in (current.execution.at,) if loc and loc != at],
        evidence=evidence,
    )
    message = f"{current.label} gives different outcomes from the baseline run ({difference})"
    return make_finding("E2", "problem", message + where, at, detail)


def _where(
    place: _Place | None,
    current: _Executed,
    before: _Executed,
    evidence: dict[str, Evidence],
) -> tuple[SourceLoc | None, str]:
    """Return the line the finding goes on and the words saying what differs there.

    The gates on both sides are added to ``evidence``.
    """
    if place is None:
        return current.execution.at, ""
    now_op = current.ops[place.now] if place.now < len(current.ops) else None
    then_op = before.ops[place.then] if place.then < len(before.ops) else None
    at, words = current.execution.at, ""
    if now_op is not None and not place.removed and now_op.at is not None:
        lead = (
            "the state parts from the baseline's at"
            if place.by_state
            else ("the first gate that differs is")
        )
        at, words = now_op.at, f"; {lead} {_gate(now_op)} here"
        evidence["gate"] = _gate(now_op)
    elif then_op is not None:
        words = "; the baseline's circuit has gates this one lacks"
    if then_op is not None:
        then_at = f" at {then_op.at.file}:{then_op.at.line}" if then_op.at else ""
        words += f" (the baseline had {_gate(then_op)}{then_at})"
        evidence["baseline_gate"] = _gate(then_op)
    return at, words


def _gate(op: Op) -> str:
    """Return a gate with its qubits (``cx`` on qubits 0, 1), so two of one name differ."""
    qubits = ", ".join(str(q) for q in op.qubits)
    return f"`{op.name}` on qubit{'s' if len(op.qubits) > 1 else ''} {qubits}"


CHECKS = [("E2", against_baseline)]
