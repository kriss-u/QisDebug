"""The check registry and the lookups every check shares.

A check is a plain function from :class:`CheckContext` to
:class:`CheckResult`: the findings it made, how many things it examined, and
why it skipped the rest. :func:`run_checks` runs the core checks and the
adapter's own, sets aside the findings a ``# qisdebug: ignore`` comment
silences, turns each result into a coverage entry (``ok``, ``problem`` or
``skipped: reason``) and numbers the findings. A check the adapter bounds
to SDK versions the run did not record is skipped with the bound's reason.

:class:`RunIndex` answers the questions most checks ask: which program a
circuit came from, which ops it held when it ran, and which user line each
op came from. Ops of a copied, bound or transpiled circuit are attributed to
the line that built the original gate, not the line that made the copy.
"""

from __future__ import annotations

import functools
from collections.abc import Callable
from typing import NamedTuple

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
from ..compat import Bounds, recorded_versions
from ..ignores import silenced
from ..model import GROUP_ORDER, Finding, SourceLoc

__all__ = [
    "Baseline",
    "Check",
    "CheckContext",
    "Checked",
    "CheckResult",
    "Detail",
    "RunIndex",
    "core_checks",
    "make_finding",
    "run_checks",
]


def core_checks() -> list[tuple[str, Check]]:
    """Return the SDK-neutral checks, as ``(rule id, check)`` pairs."""
    from . import baseline, expectations, objects, paulis, pipeline, reads, structure

    return [
        *structure.CHECKS,
        *paulis.CHECKS,
        *objects.CHECKS,
        *pipeline.CHECKS,
        *reads.CHECKS,
        *expectations.CHECKS,
        *baseline.CHECKS,
    ]


class Checked(NamedTuple):
    """Every check's outcome: numbered findings, those an ignore comment silenced, and coverage."""

    findings: list[Finding]
    ignored: list[Finding]
    coverage: dict[str, str]
    places: dict[str, list[SourceLoc]]


def run_checks(context: CheckContext) -> Checked:
    """Run every check; return the numbered findings, a status per check and what each examined.

    Findings an ignore comment silences are numbered after the rest, so the
    ids of the findings shown run without gaps.
    """
    findings: list[Finding] = []
    ignored: list[Finding] = []
    coverage: dict[str, str] = {}
    places: dict[str, list[SourceLoc]] = {}
    outside_bounds = _bounds_of(context)
    for rule, check in [*core_checks(), *context.adapter.checks()]:
        if context.budget.expired():
            coverage[rule] = "skipped: analysis timeout"
            continue
        outside = outside_bounds(rule)
        if outside is not None:
            coverage[rule] = f"skipped: {outside}"
            continue
        try:
            result = check(context)
        except Exception as error:  # a failing check is a gap to report, not a crash
            coverage[rule] = f"skipped: check failed ({type(error).__name__}: {error})"[:200]
            continue
        quiet = [f for f in result.findings if silenced(f, context.run.ignores)]
        loud = [f for f in result.findings if f not in quiet]
        coverage[rule] = _status(rule, result, loud, len(_ordered(quiet)))
        if result.places:
            places[rule] = result.places
        findings.extend(loud)
        ignored.extend(quiet)
    shown = _ordered(findings)
    numbered = [
        finding.model_copy(update={"id": f"{finding.rule}-{n}"})
        for n, finding in enumerate([*shown, *_ordered(ignored)], 1)
    ]
    return Checked(numbered[: len(shown)], numbered[len(shown) :], coverage, places)


def _bounds_of(context: CheckContext) -> Callable[[str], str | None]:
    """Return a lookup of why a rule does not apply to the SDK versions the run recorded."""
    bounds = Bounds({}) if context.ignore_bounds else context.adapter.bounds()
    versions = recorded_versions(context.run.manifest, context.adapter.sdk_package)
    return functools.partial(bounds.outside, versions=versions)


def _status(rule: str, result: CheckResult, findings: list[Finding], ignored: int) -> str:
    """Return a check's coverage status, saying how much it checked.

    ``ok: 2 assertions checked``, ``n/a: no assertions in this run`` when
    there was nothing of its kind to look at, or ``skipped: reason`` when
    there was but it could not be checked. Findings silenced by an ignore
    comment are counted, ``(1 ignored)``, so a quiet check that found
    something never reads as a plain pass.
    """
    note = f" ({ignored} ignored)" if ignored else ""
    if findings:
        severity = "problem" if any(f.severity == "problem" for f in findings) else "warning"
        return severity + note
    reasons = sorted(set(result.skipped))
    if result.examined == 0 and reasons:
        return "skipped: " + "; ".join(reasons) + note
    if result.examined == 0:
        return f"n/a: no {catalogue.info(rule).many} in this run{note}"
    done = f"ok: {catalogue.counted(rule, result.examined)} checked{note}"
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
