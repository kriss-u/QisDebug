"""P10: an ideal Estimator returned a value its circuit and observable do not have.

Sampler counts are compared with the exact distribution (P3, P4); this does
the same for an Estimator's values. The circuit that ran is simulated with
the parameter values the run gave it, and each observable's exact value
compared with the one returned. It found that Aer ignores the angle of a
``crx``, ``cry``, ``crz`` or ``cp`` whose value comes with the run
(qiskit-aer #2323): every point of the sweep reads as if the angle were 0.

An Estimator with a precision returns noisy values, so a difference counts
only beyond :data:`SIGMAS` standard errors. The standard error is taken as
the largest of the one returned, the precision asked for, and the precision
times the most the observable's terms can spread, since a sampled estimate
can report a standard error of 0 when every shot agreed.
"""

from __future__ import annotations

import math
from typing import NamedTuple

import numpy as np

from ..core.adapter import Skip
from ..core.checks import CheckContext, CheckResult, Detail, make_finding
from ..core.model import Execution, ExecItem, Finding, FindingTarget
from . import shadow

SIGMAS = 5.0
# Aer in single precision, or with a truncated matrix product state, is off by about 1e-5.
TOLERANCE = 1e-4
MAX_BINDINGS = 16
MAX_LISTED = 3
NOISY_REASON = (
    "noisy or non-ideal backend; to run it, also estimate on an ideal simulator "
    "(StatevectorEstimator)"
)
SWEPT_BY_AER = frozenset({"crx", "cry", "crz", "cp"})


class _Value(NamedTuple):
    """One value an Estimator returned: its place, parameter values, observable and exact value."""

    place: int
    binding: int
    observable: int
    returned: float
    exact: float = 0.0


def _placed(item: ExecItem) -> list[_Value] | None:
    """Return which parameter values and observable each returned value belongs to.

    Qiskit broadcasts the two arrays together. None when the run does not
    say how (a run file from before their shapes were recorded).
    """
    if item.evs is None or item.observables_shape is None or item.bindings_shape is None:
        return None
    bindings = np.arange(math.prod(item.bindings_shape)).reshape(item.bindings_shape)
    observables = np.arange(math.prod(item.observables_shape)).reshape(item.observables_shape)
    rows, terms = (a.ravel() for a in np.broadcast_arrays(bindings, observables))
    if len(rows) != len(item.evs):
        return None
    return [
        _Value(place, int(row), int(term), returned)
        for place, (row, term, returned) in enumerate(zip(rows, terms, item.evs))
    ]


def _chosen(bindings: list[int]) -> set[int]:
    """Return up to :data:`MAX_BINDINGS` of ``bindings``, evenly spread, ends included."""
    distinct = sorted(set(bindings))
    if len(distinct) <= MAX_BINDINGS:
        return set(distinct)
    picks = np.linspace(0, len(distinct) - 1, MAX_BINDINGS).round().astype(int)
    return {distinct[pick] for pick in picks}


def _wrong(
    context: CheckContext, item: ExecItem, data: str, placed: list[_Value], precision: float
) -> list[_Value] | Skip:
    """Return the values that are not the circuit's, each with the exact one."""
    observables = item.observables or []
    wrong: list[_Value] = []
    for binding in sorted({value.binding for value in placed}):
        values = item.parameter_values[binding] if item.parameter_values else None
        exact = shadow.expectation_values(data, values, observables, context.budget)
        if isinstance(exact, Skip):
            return exact
        for value in placed:
            if value.binding != binding:
                continue
            estimate = exact[value.observable]
            reported = item.stds[value.place] if item.stds else 0.0
            error = max(reported, precision, precision * estimate.spread) if precision else 0.0
            size = max(1.0, sum(abs(w) for w in observables[value.observable].values()))
            if abs(value.returned - estimate.value) > SIGMAS * error + TOLERANCE * size:
                wrong.append(value._replace(exact=estimate.value))
    return sorted(wrong)


def _next_step(context: CheckContext, execution: Execution, item: ExecItem, data: str) -> str:
    """Return what to do, naming Aer's fault with swept controlled rotations when it applies."""
    instructions = context.adapter.instructions(data)
    names = set() if isinstance(instructions, Skip) else {i.name for i in instructions}
    affected = sorted(names & SWEPT_BY_AER)
    if item.parameter_values and affected and "qiskit_aer" in execution.backend.cls:
        gates = ", ".join(f"`{name}`" for name in affected)
        return (
            f"Aer ignores the angle of a controlled rotation ({gates} here) when its value is "
            "given with the run (qiskit-aer #2323). Transpile to `basis_gates=['cx', 'u']`, or "
            "bind the values first with `assign_parameters`."
        )
    return "Compare with `StatevectorEstimator` on the same circuit, observable and values."


def _shown(value: float) -> str:
    """Return ``value`` to four digits, with rounding dust such as 2e-16 shown as 0."""
    return f"{round(value, 6) + 0.0:.4g}"


def _finding(
    execution: Execution, item: ExecItem, wrong: list[_Value], checked: int, step: str
) -> Finding:
    shown = "; ".join(
        f"{_shown(value.returned)} where the circuit gives {_shown(value.exact)}"
        + (f" (value {value.place + 1})" if checked > 1 else "")
        for value in wrong[:MAX_LISTED]
    )
    message = (
        f"{len(wrong)} of the {checked} value(s) checked from this Estimator are not the "
        f"observable's on the circuit that ran: {shown}"
    )
    detail = Detail(
        next_step=step,
        target=FindingTarget(program=item.program, stage="executed") if item.program else None,
        evidence={
            "returned": wrong[0].returned,
            "exact": wrong[0].exact,
            "wrong": len(wrong),
            "checked": checked,
        },
    )
    return make_finding("P10", "problem", message, execution.at, detail)


def estimated_values(context: CheckContext) -> CheckResult:
    """P10: a value from an ideal Estimator is not the observable's on the circuit that ran."""
    result = CheckResult()
    for execution, _, item in context.index.submitted_items():
        if execution.kind != "estimator" or item.evs is None or item.circuit_b64 is None:
            continue
        if not execution.backend.ideal:
            result.skipped.append(NOISY_REASON)
            continue
        if context.budget.expired():
            result.skipped.append("analysis timeout")
            break
        placed = _placed(item)
        if placed is None or item.precision is None:
            result.skipped.append("the run does not record the Estimator's shapes and precision")
            continue
        chosen = _chosen([value.binding for value in placed])
        kept = [value for value in placed if value.binding in chosen]
        wrong = _wrong(context, item, item.circuit_b64, kept, item.precision)
        if isinstance(wrong, Skip):
            result.skipped.append(wrong.reason)
            continue
        result.saw(execution.at)
        if len(kept) < len(placed):
            total = len({value.binding for value in placed})
            result.skipped.append(f"checked {len(chosen)} of {total} sets of parameter values")
        if wrong:
            step = _next_step(context, execution, item, item.circuit_b64)
            result.findings.append(_finding(execution, item, wrong, len(kept), step))
    return result


CHECKS = [("P10", estimated_values)]
