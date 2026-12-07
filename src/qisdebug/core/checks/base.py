"""The types every check shares: results, the run index, the context and finding builder.

Kept apart from the package ``__init__`` so the rule modules can import them
without importing the registry that imports the rule modules.
"""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from pydantic import BaseModel, Field

from .. import catalogue
from ..budget import Budget
from ..model import (
    ExecItem,
    Execution,
    Finding,
    FindingTarget,
    Lineage,
    Op,
    Program,
    Run,
    Severity,
    SourceLoc,
    Transpile,
    group_of,
)

if TYPE_CHECKING:
    from ..adapter import Adapter

ALIGNED_DERIVATIONS = frozenset({"copy", "assign_parameters"})
MAX_PLACES = 50

Evidence = float | int | str | bool | None | list[str]


# A noisy run cannot be compared with exact probabilities. qisdebug never runs
# anything itself, so the reason names how the user can get the check to run.
NOISY_REASON = (
    "noisy or non-ideal backend; to run it, also run the circuit on an ideal "
    "simulator (StatevectorSampler or AerSimulator)"
)


class Detail(BaseModel):
    """The optional parts of a finding."""

    next_step: str = ""
    target: FindingTarget | None = None
    related: list[SourceLoc] = Field(default_factory=list)
    evidence: dict[str, Evidence] = Field(default_factory=dict)


def flat(distribution: Mapping[str, float] | Mapping[str, int]) -> dict[str, float]:
    """Return a distribution with register separators removed from its keys."""
    joined: dict[str, float] = {}
    for key, value in distribution.items():
        bits = key.replace(" ", "")
        joined[bits] = joined.get(bits, 0.0) + float(value)
    return joined


def make_finding(
    rule: str, severity: Severity, message: str, at: SourceLoc | None, detail: Detail
) -> Finding:
    """Build a finding; its id is assigned when the analysis numbers all findings."""
    return Finding(
        id="",
        rule=rule,
        severity=severity,
        group=group_of(rule),
        title=catalogue.info(rule).title,
        message=message,
        at=at,
        related=detail.related,
        target=detail.target,
        next_step=detail.next_step,
        evidence=detail.evidence,
    )


@dataclass
class CheckResult:
    """What one check found, how many things it examined, and where they are in the source."""

    findings: list[Finding] = field(default_factory=list)
    examined: int = 0
    skipped: list[str] = field(default_factory=list)
    places: list[SourceLoc] = field(default_factory=list)

    def saw(self, at: SourceLoc | None) -> None:
        """Count one examined thing, keeping its source line for the Coverage tab."""
        self.examined += 1
        if at is not None and len(self.places) < MAX_PLACES:
            if all((p.file, p.line) != (at.file, at.line) for p in self.places):
                self.places.append(at)


Check = Callable[["CheckContext"], CheckResult]


class RunIndex:
    """Lookups over one run, built once per analysis."""

    def __init__(self, run: Run) -> None:
        self.run = run
        self.programs: dict[str, Program] = {p.id: p for p in run.programs}
        grouped: dict[str, list[Op]] = defaultdict(list)
        for op in run.ops:
            grouped[op.program].append(op)
        self.ops: dict[str, list[Op]] = {
            pid: sorted(ops, key=lambda o: o.index) for pid, ops in grouped.items()
        }
        self.parents: dict[str, Lineage] = {edge.child: edge for edge in run.lineage}
        self.children: dict[str, list[Lineage]] = defaultdict(list)
        for edge in run.lineage:
            self.children[edge.parent].append(edge)
        self.transpile_by_output: dict[str, Transpile] = {
            t.output: t for t in run.transpiles if t.output
        }
        self._resolved: dict[str, list[Op]] = {}

    def transpile_of(self, program_id: str | None) -> Transpile | None:
        """Return the transpile that produced ``program_id``, looking through copies of its output.

        ``measure_all(inplace=False)`` and ``copy()`` on a transpiled circuit
        run a copy of the transpile's output, which still ran what was
        transpiled.
        """
        seen: set[str] = set()
        current = program_id
        while current is not None and current not in seen:
            transpile = self.transpile_by_output.get(current)
            if transpile is not None:
                return transpile
            seen.add(current)
            edge = self.parents.get(current)
            current = edge.parent if edge is not None and edge.via == "copy" else None
        return None

    def resolved_ops(self, program_id: str) -> list[Op]:
        """Return a program's ops with copied and bound ops attributed to their original lines."""
        if program_id in self._resolved:
            return self._resolved[program_id]
        ops = self.ops.get(program_id, [])
        edge = self.parents.get(program_id)
        if edge is not None and edge.via in ALIGNED_DERIVATIONS and edge.parent != program_id:
            parent = {op.index: op for op in self.resolved_ops(edge.parent)}
            ops = [
                op.model_copy(
                    update={"at": parent[op.index].at, "callers": parent[op.index].callers}
                )
                if op.origin == "derived" and op.index in parent and op.index < edge.parent_version
                else op
                for op in ops
            ]
        self._resolved[program_id] = ops
        return ops

    def logical_ops(self, item: ExecItem) -> tuple[str, list[Op]] | None:
        """Return the built program behind an executed item and its ops as they were when it ran.

        For a transpiled circuit, or a copy of one, this is the transpile's
        input at the version that was transpiled; otherwise the executed
        program itself.
        """
        if item.program is None:
            return None
        transpile = self.transpile_of(item.program)
        if transpile is not None:
            ops = self.resolved_ops(transpile.input)
            return transpile.input, [op for op in ops if op.index < transpile.input_version]
        ops = self.resolved_ops(item.program)
        limit = item.version if item.version is not None else len(ops)
        return item.program, [op for op in ops if op.index < limit]

    def added_after_transpile(self, item: ExecItem) -> bool:
        """Return whether the program added instructions to a transpiled circuit before it ran."""
        limit = item.version if item.version is not None else math.inf
        ops = self.ops.get(item.program or "", [])
        return any(op.origin != "derived" and op.index < limit for op in ops)

    def submitted_items(self) -> list[tuple[Execution, int, ExecItem]]:
        """Return every item sent to run, whether or not its results came back."""
        return [
            (execution, index, item)
            for execution in self.run.executions
            for index, item in enumerate(execution.items)
        ]

    def measured_items(self) -> list[tuple[Execution, int, ExecItem]]:
        """Return every executed item that produced counts."""
        return [
            (execution, index, item)
            for execution in self.run.executions
            for index, item in enumerate(execution.items)
            if item.counts is not None
        ]


@dataclass
class Baseline:
    """The run E2 compares with: its file name and path, and the run or why it could not be read."""

    label: str
    run: Run | None = None
    problem: str = ""
    path: str | None = None


@dataclass
class CheckContext:
    """What a check may use: the run, its index, the SDK adapter and the analysis budget."""

    run: Run
    index: RunIndex
    adapter: Adapter
    budget: Budget
    baseline: Baseline | None = None
    ignore_bounds: bool = False
    _distributions: dict[tuple[str, str], dict[str, float] | str] = field(default_factory=dict)

    def built_bytes(self, item: ExecItem) -> str | None:
        """Return the bytes of the circuit as built behind an executed item.

        For a transpiled circuit that is the transpile's input, so a
        transpiler or layout fault shows as a difference from it. When the
        program added instructions to the transpiled circuit itself (a
        ``measure_all()`` on the result, say), the input lacks them, so the
        circuit that ran is the one it built.
        """
        transpile = self._built_from(item)
        return transpile.input_b64 if transpile is not None else item.circuit_b64

    def built_program(self, item: ExecItem) -> Program | None:
        """Return the program whose bytes :meth:`built_bytes` gives, with its registers."""
        transpile = self._built_from(item)
        program_id = transpile.input if transpile is not None else item.program
        return self.index.programs.get(program_id or "")

    def _built_from(self, item: ExecItem) -> Transpile | None:
        """Return the transpile whose input stands for ``item`` as built, if one does."""
        transpile = self.index.transpile_of(item.program)
        if (
            transpile is not None
            and transpile.input_b64 is not None
            and not self.index.added_after_transpile(item)
        ):
            return transpile
        return None

    def exact_distribution(
        self, circuit_b64: str | None, parameter_values: list[list[float]] | None
    ) -> dict[str, float] | str:
        """Return a circuit's exact outcome distribution, or the reason it could not be computed.

        Results are cached per circuit and parameter values, so a circuit
        that is both sampled and read is simulated once.
        """
        if circuit_b64 is None:
            return "circuit bytes were not recorded"
        key = (circuit_b64, repr(parameter_values))
        if key not in self._distributions:
            outcome = self.adapter.exact_distribution(circuit_b64, parameter_values, self.budget)
            self._distributions[key] = outcome if isinstance(outcome, dict) else outcome.reason
        return self._distributions[key]
