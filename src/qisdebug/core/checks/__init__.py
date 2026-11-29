"""The check registry and the lookups every check shares.

A check is a plain function from :class:`CheckContext` to
:class:`CheckResult`: the findings it made, how many things it examined, and
why it skipped the rest. :func:`run_checks` runs the core checks and the
adapter's own, turns each result into a coverage entry (``ok``, ``problem``
or ``skipped: reason``) and numbers the findings.

:class:`RunIndex` answers the questions most checks ask: which program a
circuit came from, which ops it held when it ran, and which user line each
op came from. Ops of a copied, bound or transpiled circuit are attributed to
the line that built the original gate, not the line that made the copy.
"""

from __future__ import annotations

from .base import (
    Baseline,
    Check,
    CheckContext,
    CheckResult,
    Detail,
    RunIndex,
    make_finding,
)
from .. import catalogue
from ..model import GROUP_ORDER, Finding, SourceLoc

__all__ = [
    "Baseline",
    "Check",
    "CheckContext",
    "CheckResult",
    "Detail",
    "RunIndex",
    "core_checks",
    "make_finding",
    "run_checks",
]


def core_checks() -> list[tuple[str, Check]]:
    """Return the SDK-neutral checks, as ``(rule id, check)`` pairs."""
    from . import baseline, expectations, pipeline, reads, structure

    return [
        *structure.CHECKS,
        *pipeline.CHECKS,
        *reads.CHECKS,
        *expectations.CHECKS,
        *baseline.CHECKS,
    ]


def run_checks(
    context: CheckContext,
) -> tuple[list[Finding], dict[str, str], dict[str, list[SourceLoc]]]:
    """Run every check; return numbered findings, a status per check and what each examined."""
    findings: list[Finding] = []
    coverage: dict[str, str] = {}
    places: dict[str, list[SourceLoc]] = {}
    for rule, check in [*core_checks(), *context.adapter.checks()]:
        if context.budget.expired():
            coverage[rule] = "skipped: analysis timeout"
            continue
        try:
            result = check(context)
        except Exception as error:  # a failing check is a gap to report, not a crash
            coverage[rule] = f"skipped: check failed ({type(error).__name__}: {error})"[:200]
            continue
        coverage[rule] = _status(rule, result)
        if result.places:
            places[rule] = result.places
        findings.extend(result.findings)
    numbered = [
        finding.model_copy(update={"id": f"{finding.rule}-{n}"})
        for n, finding in enumerate(_ordered(findings), 1)
    ]
    return numbered, coverage, places


def _status(rule: str, result: CheckResult) -> str:
    """Return a check's coverage status, saying how much it checked.

    ``ok: 2 assertions checked``, ``n/a: no assertions in this run`` when
    there was nothing of its kind to look at, or ``skipped: reason`` when
    there was but it could not be checked.
    """
    if result.findings:
        return "problem" if any(f.severity == "problem" for f in result.findings) else "warning"
    reasons = sorted(set(result.skipped))
    if result.examined == 0 and reasons:
        return "skipped: " + "; ".join(reasons)
    if result.examined == 0:
        return f"n/a: no {catalogue.info(rule).many} in this run"
    done = f"ok: {catalogue.counted(rule, result.examined)} checked"
    return f"{done} (some skipped: {'; '.join(reasons)})" if reasons else done


def _ordered(findings: list[Finding]) -> list[Finding]:
    """Return ``findings`` without duplicates, in the order every surface lists them.

    Grouped (structure, what ran, reading results, expectations), with any
    group that holds a problem first; within a group, problems first, then
    by location.
    """
    unique: dict[tuple[str, str, int], Finding] = {}
    for finding in findings:
        key = (
            finding.rule,
            finding.at.file if finding.at else "",
            finding.at.line if finding.at else 0,
        )
        unique.setdefault(key, finding)
    troubled = {f.group for f in unique.values() if f.severity == "problem"}
    return sorted(
        unique.values(),
        key=lambda f: (
            f.group not in troubled,
            GROUP_ORDER.index(f.group),
            f.severity != "problem",
            f.at.file if f.at else "",
            f.at.line if f.at else 0,
            f.rule,
        ),
    )
