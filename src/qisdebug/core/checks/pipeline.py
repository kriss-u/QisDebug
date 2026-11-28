"""Pipeline checks (group "What ran", P1-P4): what ran differs from what was built.

* **P1** gates were added to a circuit after it was transpiled, and the
  transpiled copy, without them, is what ran (problem)
* **P3** an ideal backend returned an outcome the circuit you built cannot
  produce (problem). For a transpiled circuit the reference is the circuit as
  it was when transpiled, so a transpiler or layout fault shows here.
* **P4** the counts are far less likely than shot noise allows under the
  exact distribution (G-test, alpha 1e-3, Holm-corrected; warning)

P3 and P4 skip noisy and non-ideal backends: their outputs always differ
from ideal, so any threshold would be a hidden expectation.
"""

from __future__ import annotations

from .. import stats
from ..model import ExecItem, Execution, Finding, FindingTarget
from .base import CheckContext, CheckResult, Detail, make_finding

ALPHA = 1e-3
MAX_LISTED = 4


def stale_transpile(context: CheckContext) -> CheckResult:
    """P1: the executed transpiled circuit is missing gates added to its source afterwards."""
    result = CheckResult()
    index = context.index
    for execution in context.run.executions:
        for item in execution.items:
            transpile = index.transpile_by_output.get(item.program or "")
            if transpile is None or item.source_version is None:
                continue
            result.saw(execution.at)
            later = [
                op
                for op in index.resolved_ops(transpile.input)
                if transpile.input_version <= op.index < item.source_version
            ]
            if not later:
                continue
            names = ", ".join(op.name for op in later[:MAX_LISTED])
            message = (
                f"this run executed a circuit transpiled before {len(later)} more gate(s) "
                f"({names}) were added to its source; those gates did not run"
            )
            detail = Detail(
                related=[
                    loc for loc in (transpile.at, *(op.at for op in later[:MAX_LISTED])) if loc
                ],
                next_step="Transpile after the circuit is complete, or again before running.",
                target=FindingTarget(
                    program=transpile.input, op_start=later[0].index, op_end=later[-1].index
                ),
                evidence={
                    "transpiled_ops": transpile.input_version,
                    "source_ops": item.source_version,
                },
            )
            result.findings.append(make_finding("P1", "problem", message, execution.at, detail))
    return result


def _reference(context: CheckContext, item: ExecItem) -> str | None:
    transpile = context.index.transpile_by_output.get(item.program or "")
    if transpile is not None and transpile.input_b64 is not None:
        return transpile.input_b64
    return item.circuit_b64


def _flat(distribution: dict[str, float] | dict[str, int]) -> dict[str, float]:
    joined: dict[str, float] = {}
    for key, value in distribution.items():
        flat = key.replace(" ", "")
        joined[flat] = joined.get(flat, 0.0) + float(value)
    return joined


def _impossible(
    execution: Execution, item: ExecItem, counts: dict[str, int], impossible: list[str]
) -> Finding:
    shown = ", ".join(f"'{k}' ({counts[k]} shots)" for k in impossible[:MAX_LISTED])
    detail = Detail(
        next_step="Compare the transpiled circuit with the one you built (layout and routing).",
        target=FindingTarget(program=item.program or "", stage="executed"),
        evidence={"impossible": impossible, "shots": sum(counts.values())},
    )
    message = f"the backend returned outcomes the built circuit cannot produce: {shown}"
    return make_finding("P3", "problem", message, execution.at, detail)


def _unlikely(execution: Execution, item: ExecItem, statistic: float, p_value: float) -> Finding:
    detail = Detail(
        next_step="Check that the circuit that ran is the one you built, and the shot count.",
        target=FindingTarget(program=item.program or "", stage="executed"),
        evidence={"g": statistic, "p_value": p_value, "alpha": ALPHA},
    )
    message = (
        "sampled counts are very unlikely under the exact distribution "
        f"(G = {statistic:.1f}, p = {p_value:.1e})"
    )
    return make_finding("P4", "warning", message, execution.at, detail)


def sampled_counts(context: CheckContext) -> CheckResult:
    """P3 and P4 together: impossible outcomes, then a G-test for the rest."""
    result = CheckResult()
    tested: list[tuple[Execution, ExecItem, float, float]] = []
    for execution, _, item in context.index.measured_items():
        if not execution.backend.ideal:
            result.skipped.append("noisy or non-ideal backend")
            continue
        exact = context.exact_distribution(_reference(context, item), item.parameter_values)
        if isinstance(exact, str):
            result.skipped.append(exact)
            continue
        result.saw(execution.at)
        counts = {k: int(v) for k, v in _flat(item.counts or {}).items()}
        impossible = stats.impossible_outcomes(counts, _flat(exact))
        if impossible:
            result.findings.append(_impossible(execution, item, counts, impossible))
            continue
        statistic, dof, p_value = stats.g_test(counts, _flat(exact))
        if dof:
            tested.append((execution, item, statistic, p_value))
    significant = stats.holm([entry[3] for entry in tested], ALPHA)
    result.findings.extend(_unlikely(*entry) for entry, flag in zip(tested, significant) if flag)
    return result


CHECKS = [("P1", stale_transpile), ("P3", sampled_counts)]
