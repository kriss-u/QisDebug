"""Recorded shot counts and ideal classical outcomes at a circuit cursor."""

from __future__ import annotations

import heapq
from typing import TYPE_CHECKING

from pydantic import BaseModel, Field, PrivateAttr

from . import locate
from .adapter import PartialMeasurement, Skip
from .model import ExecItem

if TYPE_CHECKING:
    from .query import Analysis

MAX_CONDITIONAL_BRANCHES = 8
OutcomeValues = dict[str, int] | dict[str, float]

class Outcome(BaseModel):
    """One classical bitstring, with a count when it came from a recording."""

    bits: str
    probability: float
    count: int | None = None


class MeasurementView(BaseModel):
    """Outcomes from one execution or from ideal simulation of a circuit prefix."""

    upto_op: int
    outcomes: list[Outcome] = Field(default_factory=list)
    shots: int | None = None
    backend: str | None = None
    register_name: str | None = None
    omitted: int = 0
    skipped: str | None = None
    _full_values: OutcomeValues | None = PrivateAttr(default=None)

    def with_outcomes(self, values: OutcomeValues, limit: int) -> MeasurementView:
        """Set the displayed rows and retain any hidden outcomes for clipboard export."""
        self.outcomes = _top(values, limit, self.shots)
        self.omitted = len(values) - len(self.outcomes)
        self._full_values = values if self.omitted else None
        return self

    def all_outcomes(self) -> list[Outcome]:
        """Return complete rows when the original histogram is available."""
        if self._full_values is None:
            return self.outcomes
        return _top(self._full_values, len(self._full_values), self.shots)

    def heading(self, cursor: int) -> str:
        """Identify the outcome source and, for recorded shots, its execution position."""
        if self.shots is None:
            return "Expected outcomes (ideal simulation)"
        label = "Recorded outcomes" if self.upto_op == cursor else "Earlier recorded outcomes"
        return f"{label} after instruction {self.upto_op}"

    def shot_summary(self) -> str:
        """Describe the shot total and backend for a recorded execution."""
        if self.shots is None:
            return ""
        backend = f" on {self.backend}" if self.backend else ""
        register = f" for {self.register_name}" if self.register_name else ""
        return f"{self.shots:,} shots{backend}{register}"


def at_cursor(
    analysis: Analysis, program: str, upto: int, top_k: int
) -> tuple[list[MeasurementView], PartialMeasurement | Skip | None]:
    """Show the latest measured version at or before the cursor, or ideal outcomes here."""
    index, adapter = analysis.index, analysis.adapter
    if upto <= 0 or program not in index.programs:
        return [], None
    first = next(
        (op.index + 1 for op in index.resolved_ops(program) if op.name == "measure"), None
    )
    data = None
    if first is None or index.transpile_of(program) is not None:
        # A transpile's recorded operations can omit the instructions created by the SDK.
        data = locate.circuit_source(index, adapter, program, upto)
        if data is not None:
            ops = adapter.instructions(data)
            if not isinstance(ops, Skip):
                first = next(
                    (i for i, op in enumerate(ops[:upto], 1) if op.name == "measure"), first
                )
    if first is None or first > upto:
        return [], None
    recorded = recorded_at(analysis, program, first, upto, top_k)
    data = data or locate.circuit_source(index, adapter, program, upto)
    conditional = adapter.partial_measurement(
        data, upto, analysis.budget, min(top_k, MAX_CONDITIONAL_BRANCHES)
    ) if data is not None else Skip(reason="circuit bytes were not recorded")
    return recorded or _expected(analysis, data, upto, top_k, conditional), conditional


def _expected(
    analysis: Analysis, data: str | None, upto: int, top_k: int,
    conditional: PartialMeasurement | Skip | None,
) -> list[MeasurementView]:
    if isinstance(conditional, PartialMeasurement) and not conditional.omitted:
        outcome = {branch.bits: branch.probability for branch in conditional.branches}
    elif data is not None:
        outcome = analysis.adapter.prefix_distribution(data, upto, analysis.budget)
    else:
        outcome = Skip(reason="circuit bytes were not recorded")
    if isinstance(outcome, Skip):
        return [MeasurementView(upto_op=upto, skipped=outcome.reason)]
    return [MeasurementView(upto_op=upto).with_outcomes(outcome, top_k)]


def _version(analysis: Analysis, item: ExecItem, program: str) -> int | None:
    if item.program == program:
        if item.version is None and item.circuit_b64 is not None:
            length = analysis.adapter.circuit_length(item.circuit_b64)
            return length if isinstance(length, int) else None
        return item.version
    index = analysis.index
    transpile = index.transpile_of(item.program)
    if (
        transpile is not None and transpile.input == program
        and not index.added_after_transpile(item)
    ):
        return transpile.input_version
    return None


def recorded_at(
    analysis: Analysis, program: str, first: int, upto: int, top_k: int
) -> list[MeasurementView]:
    """Return the recorded histograms at the latest eligible execution position."""
    latest = first
    found: list[MeasurementView] = []
    for execution, _, item in analysis.index.submitted_items():
        if not item.counts and not item.counts_by_register:
            continue
        version = _version(analysis, item, program)
        if version is None or not latest <= version <= upto:
            continue
        reports = _sample_reports(item, execution.backend.name, version, top_k)
        if not reports:
            continue
        if version > latest:
            latest = version
            found.clear()
        found.extend(reports)
    return found


def _sample_reports(
    item: ExecItem, backend: str | None, version: int, top_k: int
) -> list[MeasurementView]:
    # Older records may have register histograms without their joint counts.
    samples: dict[str | None, dict[str, int]] = (
        {None: item.counts} if item.counts else dict((item.counts_by_register or {}).items())
    )
    found = []
    for register, counts in samples.items():
        shots = sum(counts.values())
        if shots <= 0:
            continue
        found.append(MeasurementView(
            upto_op=version, shots=shots, backend=backend, register_name=register,
        ).with_outcomes(counts, top_k))
    return found


def _top(values: OutcomeValues, limit: int, shots: int | None = None) -> list[Outcome]:
    top = heapq.nsmallest(limit, values.items(), key=lambda item: (-item[1], item[0]))
    return [
        Outcome(
            bits=bits, probability=value / shots if shots else value,
            count=int(value) if shots else None,
        )
        for bits, value in top
    ]


def as_text(results: list[MeasurementView], cursor: int) -> str:
    """Copy outcome labels at full width with shot counts and percentages."""
    sections = []
    for result in results:
        lines = [result.heading(cursor)]
        if result.shots is not None:
            lines.append(result.shot_summary())
        if result.skipped:
            lines.append(f"Unavailable: {result.skipped}")
        outcomes = result.all_outcomes()
        lines.extend(
            f"{row.bits}  "
            + (f"{row.count:,}  " if row.count is not None else "")
            + f"{row.probability:.2%}"
            for row in outcomes
        )
        if result.omitted and len(outcomes) == len(result.outcomes):
            lines.append(f"{result.omitted:,} more outcomes")
        sections.append("\n".join(lines))
    return "\n\n".join(sections)
