"""The read API every surface uses: the CLI, the GUI bridge and the MCP tools.

Surfaces never compute findings or touch run files themselves; they call
these functions and render what comes back. Every function returns pydantic
models, so ``model_dump(mode="json")`` is the ``--json`` and MCP payload.

A run is named by a path, by its id (the file name without ``.qdrun``), by
an unambiguous prefix of the id, or not at all (the newest run). Loading a
run always goes through :func:`~.analyzer.ensure_analyzed`, so a reader
never sees a run without its findings.

Source excerpts are read from disk at query time and scrubbed again, since
the file may have changed (and gained a secret) after the run was recorded.
"""

from __future__ import annotations

import base64
import cmath
import hashlib
import json
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray
from pydantic import BaseModel, Field

from . import analyzer, compare as comparing, locate, runfile
from .adapter import Adapter, Amplitudes, Skip, load_adapter
from .budget import Budget
from .checks.base import RunIndex
from .checks.expectations import Expectation, ExpectationReport, evaluate
from .config import Config
from .errors import QisDebugError, RunNotFoundError
from .model import Coverage, Finding, Op, Program, Run, Severity, SourceLoc, Transpile
from .redact import Redactor

DEFAULT_TOP_K = 8
MAX_TOP_K = 64
EXCERPT_LINES = 5
CIRCUIT_CONTEXT = 3
MAX_RESPONSE_BYTES = 8192


class RunSummary(BaseModel):
    """One run in a listing."""

    id: str
    path: str
    script: str | None = None
    cwd: str | None = None
    started: float
    analysis: str
    problems: int = 0
    warnings: int = 0
    skipped_checks: int = 0


class SourceLine(BaseModel):
    """One line of a source excerpt."""

    number: int
    text: str
    marked: bool = False


class SourceExcerpt(BaseModel):
    """Lines around a source location, scrubbed of secrets."""

    file: str
    line: int
    lines: list[SourceLine] = Field(default_factory=list)
    changed_since_run: bool = False
    missing: bool = False


class OpView(BaseModel):
    """An op in compact form, for listings and circuit excerpts."""

    index: int
    name: str
    qubits: list[int]
    clbits: list[int] = Field(default_factory=list)
    params: list[float | str] = Field(default_factory=list)
    at: str | None = None


class OpGroup(BaseModel):
    """Consecutive ops added by one function, which the GUI can collapse."""

    function: str
    file: str | None = None
    op_start: int
    op_end: int


class FindingStop(BaseModel):
    """Where a finding sits in a circuit: after ``upto`` instructions, at the finding's line.

    A finding's line may add nothing to the circuit (a ``compose`` whose
    result is lost, a ``counts`` lookup after the run), so stepping by line
    stops here as well as at the lines that added instructions.
    """

    finding: str
    severity: Severity
    at: str
    upto: int


class ProgramView(BaseModel):
    """A program's ops, drawn in layers, grouped by function, and where its findings sit."""

    program: Program
    ops: list[OpView]
    layers: list[list[int]]
    groups: list[OpGroup]
    depth: int
    executed: bool
    stops: list[FindingStop] = Field(default_factory=list)
    bindings: dict[str, list[float]] = Field(default_factory=dict)


class Amplitude(BaseModel):
    """One basis state's amplitude, as magnitude and phase (radians)."""

    basis: str
    magnitude: float
    phase: float
    probability: float


class StateView(BaseModel):
    """The top amplitudes after a program prefix, with each qubit's chance of reading 1.

    Basis labels put qubit 0 on the right, as Qiskit does.
    """

    program: str
    upto_op: int
    num_qubits: int | None = None
    top: list[Amplitude] = Field(default_factory=list)
    p1: list[float] = Field(default_factory=list)
    bloch: list[tuple[float, float, float]] = Field(default_factory=list)
    skipped: str | None = None
    bit_order: str = "qubit 0 is the rightmost character of each basis label"


class Drawing(BaseModel):
    """The SDK's own drawing of a program prefix, as base64 PNG bytes or as text."""

    program: str
    upto_op: int
    png_b64: str | None = None
    text: str | None = None
    first_op: int = 0
    skipped: str | None = None


class HitView(BaseModel):
    """One stretch of ops a source line added, with the ops."""

    program: str
    program_name: str | None = None
    iteration: int
    op_start: int
    op_end: int
    ops: list[OpView]


class OpsAt(BaseModel):
    """What a source line (or one iteration of it) added, and the state after it."""

    at: str
    hits: list[HitView]
    chosen: HitView | None = None
    circuit: list[OpView] = Field(default_factory=list)
    state: StateView | None = None


class FindingDetail(BaseModel):
    """One finding with everything needed to act on it."""

    finding: Finding
    source: SourceExcerpt | None = None
    call_path: list[str] = Field(default_factory=list)
    circuit: list[OpView] = Field(default_factory=list)
    state: StateView | None = None


class ProgramDiff(BaseModel):
    """How one circuit differs between two runs."""

    name: str | None
    program_a: str
    program_b: str
    matched_by: str
    first_divergent_op: int | None = None
    at_a: str | None = None
    at_b: str | None = None
    op_a: OpView | None = None
    op_b: OpView | None = None
    size_delta: int = 0
    depth_delta: int = 0
    counts_total_variation: float | None = None


class RunDiff(BaseModel):
    """The differences between two runs, circuit by circuit."""

    run_a: str
    run_b: str
    programs: list[ProgramDiff] = Field(default_factory=list)
    only_in_a: list[str] = Field(default_factory=list)
    only_in_b: list[str] = Field(default_factory=list)
    findings_only_in_a: list[str] = Field(default_factory=list)
    findings_only_in_b: list[str] = Field(default_factory=list)


def run_dir(config: Config | None = None) -> Path:
    """Return the run directory the environment and ``config`` select."""
    return Config.from_env(config).run_dir


def resolve_run(ref: str | Path | None, directory: Path | None = None) -> Path:
    """Return the run file ``ref`` names: a path, a run id, an id prefix, or None for the newest."""
    base = directory if directory is not None else run_dir()
    if ref is None:
        return runfile.latest(base)
    candidate = Path(ref)
    if candidate.suffix == runfile.SUFFIX or candidate.exists():
        if not candidate.exists():
            raise RunNotFoundError(f"no run file at {candidate}")
        return candidate
    exact = base / f"{ref}{runfile.SUFFIX}"
    if exact.exists():
        return exact
    matches = sorted(base.glob(f"{ref}*{runfile.SUFFIX}"))
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise RunNotFoundError(f"no run '{ref}' in {base}")
    raise QisDebugError(f"'{ref}' matches {len(matches)} runs; give more of the id")


def run_id(path: Path) -> str:
    """Return the id of the run file at ``path``."""
    return path.name.removesuffix(runfile.SUFFIX)


def runs(directory: Path | None = None, limit: int | None = None) -> list[RunSummary]:
    """List the runs in ``directory``, newest first, without analysing any of them."""
    base = directory if directory is not None else run_dir()
    paths = sorted(
        base.glob(f"*{runfile.SUFFIX}"),
        key=lambda p: (p.stat().st_mtime_ns, p.name),
        reverse=True,
    )
    summaries = []
    for path in paths[:limit] if limit else paths:
        try:
            run = runfile.read(path)
        except QisDebugError:
            continue
        problems = sum(f.severity == "problem" for f in run.findings)
        summaries.append(
            RunSummary(
                id=run_id(path),
                path=str(path.resolve()),
                script=run.manifest.script,
                cwd=run.manifest.cwd,
                started=run.manifest.started,
                analysis=run.manifest.analysis.state,
                problems=problems,
                warnings=len(run.findings) - problems,
                skipped_checks=sum(s.startswith("skipped") for s in run.coverage.checks.values()),
            )
        )
    return summaries


def load(ref: str | Path | None, directory: Path | None = None) -> tuple[Path, Run]:
    """Return the path and the analysed run ``ref`` names."""
    path = resolve_run(ref, directory)
    return path, analyzer.ensure_analyzed(path)


def findings(run: Run) -> list[Finding]:
    """Return the run's findings, problems first."""
    return list(run.findings)


def coverage(run: Run) -> Coverage:
    """Return what was and wasn't recorded or checked."""
    return run.coverage


def finding_by_id(run: Run, finding_id: str | int) -> Finding:
    """Return a finding by id (``S1-1``) or by its 1-based position in the list."""
    text = str(finding_id)
    for finding in run.findings:
        if finding.id == text:
            return finding
    if text.isdigit() and 1 <= int(text) <= len(run.findings):
        return run.findings[int(text) - 1]
    known = ", ".join(f.id for f in run.findings) or "none"
    raise QisDebugError(f"no finding '{finding_id}' in this run (findings: {known})")


def _read_source(run: Run, file: str, sha256: str | None) -> tuple[list[str], bool] | None:
    """Return the file's lines as they are now and whether it changed since the run, or None."""
    path = Path(file)
    if not path.is_absolute():
        path = Path(run.manifest.cwd) / path
    try:
        content = path.read_bytes()
    except OSError:
        return None
    changed = sha256 is not None and hashlib.sha256(content).hexdigest() != sha256
    return content.decode("utf-8", errors="replace").splitlines(), changed


def source(
    run: Run, loc: SourceLoc, around: int = EXCERPT_LINES, redactor: Redactor | None = None
) -> SourceExcerpt:
    """Return the scrubbed source lines around ``loc``, read from disk now."""
    excerpt = SourceExcerpt(file=loc.file, line=loc.line)
    found = _read_source(run, loc.file, loc.sha256)
    if found is None:
        return excerpt.model_copy(update={"missing": True})
    text, changed = found
    scrub = redactor or Redactor(Config.from_env().redact_patterns)
    first = max(1, loc.line - around)
    last = min(len(text), loc.line + around)
    lines = [
        SourceLine(number=n, text=scrub.scrub_text(text[n - 1]), marked=n == loc.line)
        for n in range(first, last + 1)
    ]
    return excerpt.model_copy(update={"lines": lines, "changed_since_run": changed})


def source_file(run: Run, file: str, redactor: Redactor | None = None) -> SourceExcerpt:
    """Return a whole recorded source file, scrubbed, with the lines that added ops marked.

    Only files the run attributes an op, a finding or an assertion to can be
    read, so a reader cannot be used to open arbitrary files.
    """
    known = [
        loc
        for loc in [op.at for op in run.ops]
        + [f.at for f in run.findings]
        + [a.at for a in run.assertions]
        if loc is not None and loc.file == file
    ]
    if not known:
        raise QisDebugError(f"the run has nothing recorded in {file}")
    found = _read_source(run, file, known[0].sha256)
    excerpt = SourceExcerpt(file=file, line=known[0].line)
    if found is None:
        return excerpt.model_copy(update={"missing": True})
    text, changed = found
    scrub = redactor or Redactor(Config.from_env().redact_patterns)
    active = {op.at.line for op in run.ops if op.at is not None and op.at.file == file}
    lines = [
        SourceLine(number=n, text=scrub.scrub_text(line), marked=n in active)
        for n, line in enumerate(text, start=1)
    ]
    return excerpt.model_copy(update={"lines": lines, "changed_since_run": changed})


def _location(loc: SourceLoc | None) -> str | None:
    return f"{loc.file}:{loc.line}" if loc else None


def op_view(op: Op) -> OpView:
    """Return ``op`` in compact form."""
    return OpView(
        index=op.index,
        name=op.name,
        qubits=op.qubits,
        clbits=op.clbits,
        params=list(op.params),
        at=_location(op.at),
    )


def _layers(ops: list[Op]) -> list[list[int]]:
    """Group ops into layers: each op goes one layer after the last op sharing a wire."""
    depth_of: dict[tuple[str, int], int] = {}
    layers: list[list[int]] = []
    for op in ops:
        wires = [("q", q) for q in op.qubits] + [("c", c) for c in op.clbits]
        layer = max((depth_of.get(w, -1) for w in wires), default=-1) + 1
        for wire in wires:
            depth_of[wire] = layer
        while len(layers) <= layer:
            layers.append([])
        layers[layer].append(op.index)
    return layers


def _groups(ops: list[Op]) -> list[OpGroup]:
    """Return runs of ops added by one function; ops with no source line form an unnamed run.

    A transpiler's output has no source lines, so its ops are one group with
    an empty name, which the views draw without a title.
    """
    groups: list[OpGroup] = []
    for op in ops:
        function = op.at.function if op.at else ""
        file = op.at.file if op.at else None
        last = groups[-1] if groups else None
        if last is not None and last.function == function and last.file == file:
            last.op_end = op.index
        else:
            groups.append(OpGroup(function=function, file=file, op_start=op.index, op_end=op.index))
    return groups


def finding_position(run: Run, finding: Finding) -> tuple[str, int] | None:
    """Return the circuit a finding is about and how many of its instructions precede it.

    A finding that names instructions sits after the last of them. One made
    at a call that derived a new circuit (``compose``, ``assign_parameters``
    and the like) sits where that call read its circuit. Any other finding
    on a circuit (one about its execution or results) sits after all of it.
    """
    target = finding.target
    if target is None:
        return None
    if target.op_end is not None:
        return target.program, target.op_end + 1
    if finding.at is not None:
        for edge in run.lineage:
            if edge.parent == target.program and edge.at is not None:
                if (edge.at.file, edge.at.line) == (finding.at.file, finding.at.line):
                    return edge.parent, edge.parent_version
    recorded = RunIndex(run).resolved_ops(target.program)
    return target.program, len(recorded or transpiled_ops(run, target.program))


def _bindings(run: Run, index: RunIndex) -> dict[str, list[float]]:
    """Return the values each named parameter was bound to anywhere in the run, in order.

    ``assign_parameters`` records the bound copy as a new circuit whose
    instructions line up with the original's, so a parameter's value is the
    number at the same place in the copy. Matching by name lets a circuit that
    was composed into the bound one (and never bound itself) show the values too.
    """
    found: dict[str, list[float]] = {}
    for edge in run.lineage:
        if edge.via != "assign_parameters":
            continue
        before = index.resolved_ops(edge.parent)[: edge.parent_version]
        after = index.resolved_ops(edge.child)
        for op, bound in zip(before, after):
            for name, value in zip(op.params, bound.params):
                if isinstance(name, str) and not isinstance(value, str):
                    values = found.setdefault(name, [])
                    if all(abs(value - seen) > 1e-12 for seen in values):
                        values.append(float(value))
    return found


def transpiled_ops(run: Run, program_id: str) -> list[Op]:
    """Return a transpile output's instructions, read back from its recorded bytes.

    The transpiler builds its output inside the SDK, where recording is off,
    so these have no source line. Other circuits without recorded ops give
    an empty list.
    """
    if program_id not in {t.output for t in run.transpiles}:
        return []
    analysis = _analysis(run)
    for data in locate.bytes_of(analysis.index, program_id):
        found = analysis.adapter.instructions(data)
        if isinstance(found, Skip):
            continue
        return [
            Op(
                program=program_id,
                index=number,
                name=item.name,
                qubits=item.qubits,
                clbits=item.clbits,
                params=item.params,
                origin="derived",
            )
            for number, item in enumerate(found)
        ]
    return []


def program(run: Run, program_id: str) -> ProgramView:
    """Return a program's ops with their layers, function groups and finding stops.

    A transpile output's ops are read back from its bytes (they were never
    recorded), so what actually ran can be stepped through too.
    """
    index = RunIndex(run)
    resolved = locate.program_by_ref(index, program_id)
    ops = index.resolved_ops(resolved) or transpiled_ops(run, resolved)
    layers = _layers(ops)
    executed = any(item.program == resolved for e in run.executions for item in e.items)
    stops = []
    for finding in run.findings:
        position = finding_position(run, finding)
        if position is not None and position[0] == resolved and finding.at is not None:
            stops.append(
                FindingStop(
                    finding=finding.id,
                    severity=finding.severity,
                    at=f"{finding.at.file}:{finding.at.line}",
                    upto=min(position[1], len(ops)),
                )
            )
    used = {p for op in ops for p in op.params if isinstance(p, str)}
    bindings = {name: values for name, values in _bindings(run, index).items() if name in used}
    return ProgramView(
        program=index.programs[resolved],
        ops=[op_view(op) for op in ops],
        layers=layers,
        groups=_groups(ops),
        depth=len(layers),
        executed=executed,
        stops=stops,
        bindings=bindings,
    )


def circuit_excerpt(
    run: Run, program_id: str, op_start: int, op_end: int, context: int = CIRCUIT_CONTEXT
) -> list[OpView]:
    """Return the ops from ``context`` before ``op_start`` to ``context`` after ``op_end``."""
    ops = RunIndex(run).resolved_ops(program_id)
    return [op_view(op) for op in ops if op_start - context <= op.index <= op_end + context]


def transpile(run: Run, program_id: str) -> list[Transpile]:
    """Return the transpiles that read or produced ``program_id``, without circuit bytes."""
    hidden = {"input_b64", "output_b64"}
    return [
        Transpile.model_validate(
            t.model_dump(exclude=hidden)
            | {"passes": [p.model_dump(exclude={"circuit_b64"}) for p in t.passes]}
        )
        for t in run.transpiles
        if program_id in (t.input, t.output)
    ]


@dataclass(frozen=True)
class _Analysis:
    """The index, adapter and budget a reader needs to simulate, created once per run."""

    index: RunIndex
    adapter: Adapter
    budget: Budget

    @classmethod
    def of(cls, run: Run) -> _Analysis:
        """Build the index and load the adapter that recorded ``run``."""
        return cls(RunIndex(run), load_adapter(run.manifest.adapter), Budget(Config.from_env()))


_ANALYSES: dict[int, tuple[Run, _Analysis]] = {}
MAX_CACHED_RUNS = 8


def _analysis(run: Run) -> _Analysis:
    """Return the cached adapter and index for ``run`` (the same object, not an equal one)."""
    cached = _ANALYSES.get(id(run))
    if cached is not None and cached[0] is run:
        return cached[1]
    if len(_ANALYSES) >= MAX_CACHED_RUNS:
        _ANALYSES.pop(next(iter(_ANALYSES)))
    analysis = _Analysis.of(run)
    _ANALYSES[id(run)] = (run, analysis)
    return analysis


def state(
    run: Run,
    program_id: str,
    upto: int,
    top_k: int = DEFAULT_TOP_K,
    still_wanted: Callable[[], bool] = lambda: True,
) -> StateView:
    """Return the top ``top_k`` amplitudes after the first ``upto`` instructions of a program.

    The state is stepped from the nearest one computed before, so moving
    the cursor costs the instructions moved over. An interactive view
    passes ``still_wanted`` (see :class:`.viewer.Latest`): once the cursor
    has moved elsewhere, the work stops, the state reached so far is kept
    for later, and the view is ``skipped`` with :data:`MOVED_ON`.
    """
    top_k = max(1, min(top_k, MAX_TOP_K))
    view = StateView(program=program_id, upto_op=upto)
    found = amplitudes(run, program_id, upto, still_wanted)
    if isinstance(found, Skip):
        return view.model_copy(update={"skipped": found.reason})
    return summarize_state(view, found, top_k)


def summarize_state(view: StateView, vector: Amplitudes, top_k: int) -> StateView:
    """Return ``view`` filled from a full state: its top amplitudes, P(1) and Bloch vectors."""
    width = int(round(np.log2(len(vector))))
    probabilities = vector.real**2 + vector.imag**2
    order = _largest(probabilities, top_k)
    top = [
        Amplitude(
            basis=format(int(i), f"0{max(width, 1)}b"),
            magnitude=float(abs(vector[i])),
            phase=float(cmath.phase(complex(vector[i]))),
            probability=float(probabilities[i]),
        )
        for i in order
        if probabilities[i] > 1e-12
    ]
    p1 = _ones(probabilities, width)
    bloch = _bloch(vector, p1, float(probabilities.sum()))
    return view.model_copy(update={"num_qubits": width, "top": top, "p1": p1, "bloch": bloch})


def amplitudes(
    run: Run, program_id: str, upto: int, still_wanted: Callable[[], bool] = lambda: True
) -> Amplitudes | Skip:
    """Return the whole state after the first ``upto`` instructions, or why it cannot be had."""
    analysis = _analysis(run)
    circuit_b64 = locate.circuit_source(analysis.index, analysis.adapter, program_id, upto)
    if circuit_b64 is None:
        return Skip(reason="no recorded circuit bytes hold this point")
    return _cached_state(analysis, circuit_b64, upto, still_wanted)


def outcomes(run: Run, program_id: str, upto: int) -> dict[str, float] | Skip:
    """Return the exact outcome distribution of the first ``upto`` instructions of a program.

    Keyed like the SDK's counts when the prefix measures, otherwise by basis
    state over all qubits.
    """
    analysis = _analysis(run)
    circuit_b64 = locate.circuit_source(analysis.index, analysis.adapter, program_id, upto)
    if circuit_b64 is None:
        return Skip(reason="no recorded circuit bytes hold this point")
    return analysis.adapter.prefix_distribution(circuit_b64, upto, analysis.budget)


def _largest(probabilities: NDArray[np.float64], count: int) -> NDArray[np.intp]:
    """Return the indices of the ``count`` largest probabilities, largest first, ties by index.

    Probabilities equal to 12 places count as tied (a uniform state's differ
    only by rounding), so the lowest basis states win ties. A partial sort:
    a full one of a 24-qubit state takes seconds.
    """
    rounded = np.round(probabilities, 12)
    if count >= len(rounded):
        return np.argsort(-rounded, kind="stable")
    cut = rounded[np.argpartition(-rounded, count - 1)[count - 1]]
    above = np.flatnonzero(rounded > cut)
    tied = np.flatnonzero(rounded == cut)[: count - len(above)]
    chosen = np.concatenate([above, tied])
    return chosen[np.lexsort((chosen, -rounded[chosen]))]


def _ones(probabilities: NDArray[np.float64], width: int) -> list[float]:
    """Return each qubit's probability of reading 1.

    The probabilities are viewed as a matrix (high qubits by low qubits);
    its column sums hold the low qubits' marginals and its row sums the
    high ones', so two passes over the state cover every qubit.
    """
    half = width // 2
    grid = probabilities.reshape(2 ** (width - half), 2**half)
    low, high = grid.sum(axis=0), grid.sum(axis=1)
    ones = []
    for qubit in range(width):
        part, shift = (low, qubit) if qubit < half else (high, qubit - half)
        ones.append(float(part.reshape(-1, 2, 2**shift)[:, 1, :].sum()))
    return ones


def _bloch(
    vector: Amplitudes, ones: list[float], total: float
) -> list[tuple[float, float, float]]:
    """Return each qubit's Bloch vector, from its reduced density matrix.

    ``z`` is P(0) - P(1), which is ``total - 2 * P(1)`` with ``total`` the
    state's squared norm; the coherence takes one pass per qubit.
    """
    conjugate = vector.conj()
    vectors = []
    for qubit, one in enumerate(ones):
        left = conjugate.reshape(-1, 2, 2**qubit)[:, 0, :]
        right = vector.reshape(-1, 2, 2**qubit)[:, 1, :]
        coherence = complex(np.einsum("ij,ij->", left, right))
        vectors.append((2 * coherence.real, 2 * coherence.imag, total - 2 * one))
    return vectors


def drawing(run: Run, program_id: str, upto: int | None = None, dark: bool = False) -> Drawing:
    """Return the SDK's drawing of the instructions before the cursor (``upto``; all if None).

    At most the last ``IMAGE_WINDOW`` of them, so a long circuit stays
    readable; ``first_op`` says where the drawing starts.
    """
    analysis = _analysis(run)
    resolved = locate.program_by_ref(analysis.index, program_id)
    length = len(analysis.index.resolved_ops(resolved)) if upto is None else upto
    view = Drawing(program=resolved, upto_op=length)
    circuit_b64 = locate.circuit_source(analysis.index, analysis.adapter, resolved, length)
    if circuit_b64 is None:
        return view.model_copy(update={"skipped": "no recorded circuit bytes hold this point"})
    start = max(0, length - IMAGE_WINDOW)
    image = analysis.adapter.draw(circuit_b64, length, dark, start)
    if isinstance(image, Skip):
        return view.model_copy(update={"skipped": image.reason})
    encoded = base64.b64encode(image).decode("ascii")
    return view.model_copy(update={"png_b64": encoded, "first_op": start})


def drawing_text(run: Run, program_id: str, upto: int | None = None, width: int = 80) -> Drawing:
    """Return the SDK's text drawing of the instructions before the cursor, ``width`` wide.

    The drawing is unfolded and its right end (where the cursor is) shown,
    with the wire labels, so a long circuit is one block, not hundreds.
    """
    analysis = _analysis(run)
    resolved = locate.program_by_ref(analysis.index, program_id)
    length = len(analysis.index.resolved_ops(resolved)) if upto is None else upto
    view = Drawing(program=resolved, upto_op=length)
    circuit_b64 = locate.circuit_source(analysis.index, analysis.adapter, resolved, length)
    if circuit_b64 is None:
        return view.model_copy(update={"skipped": "no recorded circuit bytes hold this point"})
    text = analysis.adapter.draw_text(circuit_b64, length)
    if isinstance(text, Skip):
        return view.model_copy(update={"skipped": text.reason})
    return view.model_copy(update={"text": right_end(text, width)})


def right_end(text: str, width: int) -> str:
    """Return an unfolded text drawing cut to its last ``width`` columns, wire labels kept.

    The cursor is at the drawing's right end, so that is the part to show;
    ``…`` marks where the cut is.
    """
    lines = text.splitlines()
    starts = [
        min((line.find(c) for c in WIRE_CHARS if c in line), default=-1) for line in lines
    ]
    label = max((s for s in starts if s > 0), default=0)
    room = max(width - label - 1, 10)
    if all(len(line) - label <= room for line in lines):
        return text
    return "\n".join(line[:label] + "…" + line[label:][-room:] for line in lines)


# States computed so far: per circuit (its bytes), after how many instructions.
# The most recently used circuit is last.
_STATES: dict[str, dict[int, Amplitudes]] = {}
MAX_CACHED_STATES = 64
MOVED_ON = "not computed: the cursor moved on"
# Views ask for states from several threads; one at a time keeps the saved
# states consistent. A request waiting here makes the one running stop at
# its next instruction (it is no longer wanted), so the wait is short.
_STATES_LOCK = threading.Lock()
IMAGE_WINDOW = 40
WIRE_CHARS = "─═┤┼├"


def _cached_state(
    analysis: _Analysis, circuit_b64: str, upto: int, still_wanted: Callable[[], bool]
) -> Amplitudes | Skip:
    """Return the state after ``upto`` instructions, stepped from the nearest saved one."""
    with _STATES_LOCK:
        return _stepped_state(analysis, circuit_b64, upto, still_wanted)


def _stepped_state(
    analysis: _Analysis, circuit_b64: str, upto: int, still_wanted: Callable[[], bool]
) -> Amplitudes | Skip:
    """Step to ``upto`` from the nearest saved state (or from zero) and save the result."""
    saved = _STATES.pop(circuit_b64, {})
    _STATES[circuit_b64] = saved
    if upto in saved:
        return saved[upto]
    nearest = min(saved, key=lambda position: abs(position - upto), default=None)
    start = None
    if nearest is not None and abs(nearest - upto) < upto:
        start = (nearest, saved[nearest])
    evolved = analysis.adapter.evolve(circuit_b64, start, upto, analysis.budget, still_wanted)
    if isinstance(evolved, Skip):
        return evolved
    saved[evolved.reached] = evolved.amplitudes
    _forget_states(analysis.budget.max_bytes // 2, circuit_b64, upto)
    return evolved.amplitudes if evolved.reached == upto else Skip(reason=MOVED_ON)


def _forget_states(max_bytes: int, circuit_b64: str, upto: int) -> None:
    """Drop saved states until they fit ``max_bytes`` (at least one is always kept).

    Other circuits' states go first, the least recently used first; then
    this circuit's states furthest from ``upto``.
    """

    def total() -> int:
        return sum(a.nbytes for states in _STATES.values() for a in states.values())

    def count() -> int:
        return sum(len(states) for states in _STATES.values())

    while (total() > max_bytes or count() > MAX_CACHED_STATES) and count() > 1:
        oldest = next(iter(_STATES))
        if oldest != circuit_b64:
            _STATES.pop(oldest)
            continue
        states = _STATES[circuit_b64]
        states.pop(max(states, key=lambda position: abs(position - upto)))


def ops_at(run: Run, at: str, top_k: int = DEFAULT_TOP_K, program_ref: str | None = None) -> OpsAt:
    """Return what ``at`` (``file:line[#k]`` or ``circuit:op``) added, and the state after it."""
    index = RunIndex(run)
    point = locate.resolve(index, at, program_ref)
    parsed = locate.parse_at(at, index)
    names = {p.id: p.name for p in run.programs}
    if parsed.file is not None and parsed.line is not None:
        found = locate.hits(index, parsed.file, parsed.line)
    else:
        found = [locate.Hit(program=point.program, op_start=point.upto - 1, op_end=point.upto - 1)]
    views = []
    for hit in found:
        ops = [
            op for op in index.ops.get(hit.program, []) if hit.op_start <= op.index <= hit.op_end
        ]
        views.append(
            HitView(
                program=hit.program,
                program_name=names.get(hit.program),
                iteration=hit.iteration or 1,
                op_start=hit.op_start,
                op_end=hit.op_end,
                ops=[op_view(op) for op in ops],
            )
        )
    chosen = next(
        (v for v in views if v.program == point.program and v.op_end == point.upto - 1), None
    )
    excerpt = (
        circuit_excerpt(run, chosen.program, chosen.op_start, chosen.op_end) if chosen else []
    )
    return OpsAt(
        at=at,
        hits=views,
        chosen=chosen,
        circuit=excerpt,
        state=state(run, point.program, point.upto, top_k),
    )


def finding_detail(run: Run, finding_id: str | int, top_k: int = DEFAULT_TOP_K) -> FindingDetail:
    """Return one finding with its source excerpt, call path, circuit excerpt and state."""
    finding = finding_by_id(run, finding_id)
    detail = FindingDetail(finding=finding)
    if finding.at is not None:
        detail.source = source(run, finding.at)
    detail.call_path = [loc for loc in (_location(r) for r in finding.related) if loc]
    target = finding.target
    if target is not None and target.op_start is not None and target.op_end is not None:
        detail.circuit = circuit_excerpt(run, target.program, target.op_start, target.op_end)
        if target.stage == "built":
            detail.state = state(run, target.program, target.op_end + 1, top_k)
    return detail


def check_expectations(
    run: Run, expectations: list[Expectation], base_dir: Path | None = None
) -> ExpectationReport:
    """Evaluate expectations at points of the run and report the first one that fails."""
    analysis = _analysis(run)
    return evaluate(analysis.index, analysis.adapter, expectations, analysis.budget, base_dir)


Executed = tuple[str, list[Op], dict[str, float] | None, str | None]


def _executed(run: Run) -> list[Executed]:
    """Return, per executed item in order, the built program, its ops then, and the counts."""
    index = RunIndex(run)
    names = {p.id: p.name for p in run.programs}
    result = []
    for execution in run.executions:
        for item in execution.items:
            logical = index.logical_ops(item)
            if logical is None:
                continue
            counts = comparing.normalize_counts(item.counts) if item.counts else None
            result.append((logical[0], logical[1], counts, names.get(logical[0])))
    return result


def _program_diff(
    left: Executed, right: Executed
) -> ProgramDiff:
    id_a, ops_a, counts_a, label = left
    id_b, ops_b, counts_b, _ = right
    entry = ProgramDiff(
        name=label,
        program_a=id_a,
        program_b=id_b,
        matched_by="execution order",
        size_delta=len(ops_b) - len(ops_a),
        depth_delta=len(_layers(ops_b)) - len(_layers(ops_a)),
    )
    changes = comparing.align_ops(ops_a, ops_b)
    if changes:
        first = changes[0]
        op_a = ops_a[first.a_start] if first.a_start < len(ops_a) else None
        op_b = ops_b[first.b_start] if first.b_start < len(ops_b) else None
        entry.first_divergent_op = min(first.a_start, first.b_start)
        entry.op_a = op_view(op_a) if op_a else None
        entry.op_b = op_view(op_b) if op_b else None
        entry.at_a = _location(op_a.at) if op_a else None
        entry.at_b = _location(op_b.at) if op_b else None
    if counts_a is not None and counts_b is not None:
        entry.counts_total_variation = comparing.compare_distributions(
            counts_a, counts_b
        ).total_variation
    return entry


def compare(run_a: Run, run_b: Run, name_a: str = "a", name_b: str = "b") -> RunDiff:
    """Compare two runs execution by execution.

    The n-th circuit run in one is paired with the n-th in the other, and
    each is compared as it was built when it ran: the first op that
    differs (with the line on each side), size and depth, and the total
    variation distance between the counts.
    """
    left, right = _executed(run_a), _executed(run_b)
    diff = RunDiff(run_a=name_a, run_b=name_b)
    for pair in zip(left, right):
        entry = _program_diff(*pair)
        if entry.first_divergent_op is not None or entry.counts_total_variation:
            diff.programs.append(entry)
    diff.only_in_a = [label or pid for pid, _, _, label in left[len(right) :]]
    diff.only_in_b = [label or pid for pid, _, _, label in right[len(left) :]]
    keys_a = {_finding_key(f) for f in run_a.findings}
    keys_b = {_finding_key(f) for f in run_b.findings}
    diff.findings_only_in_a = sorted(keys_a - keys_b)
    diff.findings_only_in_b = sorted(keys_b - keys_a)
    return diff


def _finding_key(finding: Finding) -> str:
    return f"{finding.rule} {_location(finding.at) or '-'}"


def fit(payload: dict[str, Any], max_bytes: int = MAX_RESPONSE_BYTES) -> dict[str, Any]:
    """Shrink the longest lists in ``payload`` until its JSON fits in ``max_bytes``.

    Lists are cut from the end, which keeps the top-ranked entries, and
    ``truncated`` names every list that was cut.
    """
    data = json.loads(json.dumps(payload))
    truncated: set[str] = set()
    while len(json.dumps(data, separators=(",", ":"))) > max_bytes:
        path, longest = _longest_list(data, "")
        if longest is None or len(longest) <= 1:
            break
        del longest[max(1, len(longest) // 2) :]
        truncated.add(path)
    if truncated:
        data["truncated"] = sorted(truncated)
    return data


def _longest_list(value: Any, path: str) -> tuple[str, list[Any] | None]:
    best: tuple[str, list[Any] | None] = (path, None)
    best_size = 0
    children: list[tuple[str, Any]] = []
    if isinstance(value, dict):
        children = [(f"{path}.{k}" if path else str(k), v) for k, v in value.items()]
    elif isinstance(value, list):
        size = len(json.dumps(value))
        if size > best_size and len(value) > 1:
            best, best_size = (path, value), size
        children = [(path, item) for item in value]
    for child_path, child in children:
        found_path, found = _longest_list(child, child_path)
        if found is not None:
            size = len(json.dumps(found))
            if size > best_size:
                best, best_size = (found_path, found), size
    return best
