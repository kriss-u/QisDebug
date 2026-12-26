"""The types every check shares: results, the run index, the context and finding builder.

Kept apart from the package ``__init__`` so the rule modules can import them
without importing the registry that imports the rule modules.
"""

from __future__ import annotations

import re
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
    ParamValue,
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
SAME_CIRCUIT = ALIGNED_DERIVATIONS | {"transpile"}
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


def _with_values(op: Op, values: Mapping[str, float]) -> Op:
    """Return ``op`` with its named parameters given their values.

    A parameter inside an expression cannot be evaluated without the SDK, so
    its value is written after the expression.
    """
    params: list[ParamValue] = []
    for param in op.params:
        if isinstance(param, str) and param in values:
            params.append(values[param])
        elif isinstance(param, str):
            used = [name for name in values if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", param)]
            given = ", ".join(f"{name}={values[name]:g}" for name in used)
            params.append(f"{param} ({given})" if given else param)
        else:
            params.append(param)
    return op if params == op.params else op.model_copy(update={"params": params})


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
        """Return the transpile behind ``program_id``, through copies and binds of its output.

        ``measure_all(inplace=False)``, ``copy()`` and ``assign_parameters``
        on a transpiled circuit run a circuit derived from the transpile's
        output, which still ran what was transpiled.
        """
        edges = self._since_transpile(program_id)
        if program_id is None or edges is None:
            return None
        return self.transpile_by_output[edges[-1].parent if edges else program_id]

    def _since_transpile(self, program_id: str | None) -> list[Lineage] | None:
        """Return the derivations from ``program_id`` back to a transpile's output, None if none."""
        edges: list[Lineage] = []
        current = program_id
        while current is not None and len(edges) <= len(self.parents):
            if current in self.transpile_by_output:
                return edges
            edge = self.parents.get(current)
            if edge is None or not edge.same_gates:
                return None
            edges.append(edge)
            current = edge.parent
        return None

    def origin(self, program_id: str) -> str:
        """Return the circuit ``program_id`` was copied, bound or transpiled from, however often."""
        seen = {program_id}
        edge = self.parents.get(program_id)
        while edge is not None and edge.via in SAME_CIRCUIT and edge.parent not in seen:
            program_id = edge.parent
            seen.add(program_id)
            edge = self.parents.get(program_id)
        return program_id

    def bound_since_transpile(self, item: ExecItem) -> dict[str, float]:
        """Return the values given with ``assign_parameters`` to the transpiled circuit that ran."""
        values: dict[str, float] = {}
        for edge in self._since_transpile(item.program) or []:
            values = edge.bound | values
        return values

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
        input at the version that was transpiled, with the values bound since
        in its parameters; otherwise the executed program itself.
        """
        if item.program is None:
            return None
        transpile = self.transpile_of(item.program)
        if transpile is not None:
            values = self.bound_since_transpile(item)
            ops = self.resolved_ops(transpile.input)
            return transpile.input, [
                _with_values(op, values) for op in ops if op.index < transpile.input_version
            ]
        ops = self.resolved_ops(item.program)
        limit = item.version if item.version is not None else len(ops)
        return item.program, [op for op in ops if op.index < limit]

    def ops_after_transpile(self, item: ExecItem) -> list[Op]:
        """Return the instructions the program added to a transpiled circuit before it ran.

        They may have been added to the circuit that ran, or to the one it
        was copied or bound from.
        """
        versions = {item.program or "": item.version}
        for edge in self._since_transpile(item.program) or []:
            versions[edge.parent] = edge.parent_version
        return [
            op
            for program, version in versions.items()
            for op in self.ops.get(program, [])
            if op.origin != "derived" and (version is None or op.index < version)
        ]

    def added_after_transpile(self, item: ExecItem) -> bool:
        """Return whether the program added instructions to a transpiled circuit before it ran."""
        return bool(self.ops_after_transpile(item))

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
        transpiler or layout fault shows as a difference from it, with the
        values bound after transpiling bound in it too. When the
        program added instructions to the transpiled circuit itself (a
        ``measure_all()`` on the result, say), the input lacks them, so the
        circuit that ran is the one it built.
        """
        transpile = self._built_from(item)
        if transpile is None or transpile.input_b64 is None:
            return item.circuit_b64
        if item.circuit_b64 is None:
            return transpile.input_b64
        values = self.index.bound_since_transpile(item)
        bound = self.adapter.bound_as(transpile.input_b64, values, item.circuit_b64)
        return bound if isinstance(bound, str) else transpile.input_b64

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
