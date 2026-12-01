"""Pipeline checks (group "What ran", P1, P3, P4, P6): what ran differs from what was built.

* **P1** gates were added to a circuit after it was transpiled, and the
  transpiled copy, without them, is what ran (problem)
* **P3** an ideal backend returned an outcome the circuit you built cannot
  produce (problem). For a transpiled circuit the reference is the circuit as
  it was when transpiled, so a transpiler or layout fault shows here.
* **P4** the counts are far less likely than shot noise allows under the
  exact distribution (G-test, alpha 1e-3, Holm-corrected; warning)
* **P6** gates were added to a circuit after its last run, and nothing used
  the circuit afterwards, so they never ran (warning)

P3 and P4 skip noisy and non-ideal backends: their outputs always differ
from ideal, so any threshold would be a hidden expectation.
"""

from __future__ import annotations

from .. import stats
from ..model import ExecItem, Execution, Finding, FindingTarget, Op, SourceLoc
from .base import CheckContext, CheckResult, Detail, flat, make_finding

ALPHA = 1e-3
MAX_LISTED = 4
NOT_INSTRUCTIONS = frozenset({"barrier", "delay"})


def stale_transpile(context: CheckContext) -> CheckResult:
    """P1: the executed transpiled circuit is missing gates added to its source afterwards."""
    result = CheckResult()
    index = context.index
    for execution in context.run.executions:
        for item in execution.items:
            transpile = index.transpile_of(item.program)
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
            home = execution.at
            transpiled = f" at {_where(transpile.at, home)}" if transpile.at else ""
            message = (
                f"this run executed a copy transpiled{transpiled}, before {len(later)} more "
                f"gate(s) were added to its source ({_gates_by_line(later, home)}); "
                "those gates did not run"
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


def _where(loc: SourceLoc, home: SourceLoc | None) -> str:
    """Return ``line N`` within ``home``'s file, or ``file:N`` for another file."""
    if home is not None and loc.file == home.file:
        return f"line {loc.line}"
    return f"{loc.file}:{loc.line}"


def _gates_by_line(ops: list[Op], home: SourceLoc | None) -> str:
    """Name the gates grouped by the line that added them, as "`cx` at line 19"."""
    groups: dict[str, list[str]] = {}
    for op in ops:
        where = f" at {_where(op.at, home)}" if op.at else ""
        names = groups.setdefault(where, [])
        if f"`{op.name}`" not in names:
            names.append(f"`{op.name}`")
    shown = [", ".join(names) + where for where, names in list(groups.items())[:MAX_LISTED]]
    more = len(groups) - MAX_LISTED
    return "; ".join(shown) + (f"; and {more} more line(s)" if more > 0 else "")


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
        exact = context.exact_distribution(context.built_bytes(item), item.parameter_values)
        if isinstance(exact, str):
            result.skipped.append(exact)
            continue
        result.saw(execution.at)
        counts = {k: int(v) for k, v in flat(item.counts or {}).items()}
        impossible = stats.impossible_outcomes(counts, flat(exact))
        if impossible:
            result.findings.append(_impossible(execution, item, counts, impossible))
            continue
        statistic, dof, p_value = stats.g_test(counts, flat(exact))
        if dof:
            tested.append((execution, item, statistic, p_value))
    significant = stats.holm([entry[3] for entry in tested], ALPHA)
    result.findings.extend(_unlikely(*entry) for entry, flag in zip(tested, significant) if flag)
    return result


def _last_runs(context: CheckContext) -> dict[str, tuple[int, SourceLoc | None]]:
    """Return, for each circuit that ran, the version that ran last and where.

    A transpiled copy's run counts as a run of its source at the version
    the source had when the copy was submitted, so gates added between the
    transpile and the run are P1's, not P6's.
    """
    index = context.index
    runs: dict[str, tuple[int, SourceLoc | None]] = {}
    for execution, _, item in index.submitted_items():
        transpile = index.transpile_of(item.program)
        program, version = (
            (transpile.input, item.source_version)
            if transpile is not None
            else (item.program, item.version)
        )
        if program is None or version is None:
            continue
        if version >= runs.get(program, (-1, None))[0]:
            runs[program] = (version, execution.at)
    return runs


def _last_consumed(context: CheckContext, program: str, ran: int) -> int | None:
    """Return the latest version of ``program`` anything consumed, or None if unknown.

    Running, transpiling, handing it on (``Statevector``, ``compose``) and
    deriving a circuit from it all consume it. ``compose`` into another
    circuit records no version of the circuit composed in, so that leaves it
    unknown.
    """
    run = context.run
    versions = [ran]
    versions += [t.input_version for t in run.transpiles if t.input == program]
    versions += [u.version for u in run.uses if u.program == program]
    versions += [e.parent_version for e in run.lineage if e.parent == program]
    if any(e.other == program for e in run.lineage):
        return None
    return max(versions)


def added_after_run(context: CheckContext) -> CheckResult:
    """P6: gates added to a circuit after it last ran, which nothing used afterwards."""
    result = CheckResult()
    for program, (ran, run_at) in _last_runs(context).items():
        result.saw(run_at)
        consumed = _last_consumed(context, program, ran)
        if consumed is None:
            continue
        later: list[Op] = [
            op
            for op in context.index.resolved_ops(program)
            if op.index >= consumed and op.name not in NOT_INSTRUCTIONS
        ]
        if not later:
            continue
        names = ", ".join(f"`{op.name}`" for op in later[:MAX_LISTED])
        message = (
            f"{len(later)} instruction(s) ({names}) were added to this circuit after it ran, "
            "and it was not run again, so the results come from the circuit without them"
        )
        detail = Detail(
            related=[loc for loc in (run_at,) if loc],
            next_step="Add them before running the circuit, or run it again after adding them.",
            target=FindingTarget(program=program, op_start=later[0].index, op_end=later[-1].index),
            evidence={"ran_ops": ran, "ops": later[-1].index + 1},
        )
        result.findings.append(make_finding("P6", "warning", message, later[0].at, detail))
    return result


CHECKS = [("P1", stale_transpile), ("P3", sampled_counts), ("P6", added_after_run)]
