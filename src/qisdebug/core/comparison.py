"""Two circuits side by side, for a finding that compares them (E2 and P5).

An E2 finding compares a circuit with the matched one in the baseline run;
a P5 finding compares a transpiled circuit with the circuit as built. The
finding's target names the other circuit (``FindingTarget.compared_with``),
and :func:`comparison` turns that into two sides a view can show next to
each other: each side's circuit, the instruction the finding is about, and
its exact outcomes.

For E2 the two circuits' gates are aligned, so a position in this run's
circuit has a matching position in the baseline's (``aligned``): a view
moves both cursors together and :func:`pair_state` returns the two states
there and how close they are. A transpiled circuit has other gates on
other qubits, so a P5 comparison has no alignment and each side keeps its
own cursor.

:func:`summary` puts it in brief for the CLI (``qisdebug show --finding``)
and agents (the MCP ``get_finding`` tool).
"""

from __future__ import annotations

import difflib
import threading
from collections.abc import Callable
from pathlib import Path

import numpy as np
from pydantic import BaseModel, Field

from . import query
from .adapter import Amplitudes, Skip
from .errors import QisDebugError
from .model import ComparedWith, Finding, Run

TOP_OUTCOMES = 16
AGREE = 1 - 1e-6

_RUNS: dict[str, tuple[int, Run]] = {}
_RUNS_LOCK = threading.Lock()
MAX_CACHED_RUNS = 4


class Side(BaseModel):
    """One circuit of a comparison: what it is, where it comes from and its outcomes."""

    title: str
    run: str
    program: query.ProgramView
    length: int
    target: tuple[int, int] | None = None
    outcomes: list[tuple[str, float]] = Field(default_factory=list)
    outcomes_skipped: str | None = None


class Comparison(BaseModel):
    """A finding's two circuits, side by side.

    ``aligned[u]`` is the baseline position matching position ``u`` in this
    run's circuit (E2 only); ``start`` is where each cursor starts: just
    after the instruction the finding is about, or at the end.
    """

    finding: str
    rule: str
    message: str
    before: Side
    after: Side
    aligned: list[int] | None = None
    start: tuple[int, int]
    distance: float | None = None


class PairState(BaseModel):
    """The state on each side at its cursor, and how close the two are.

    ``fidelity`` is None when the two cannot be compared as states (a
    transpiled circuit lives on other qubits); ``note`` then says why.
    """

    before: query.StateView
    after: query.StateView
    fidelity: float | None = None
    note: str | None = None


def comparison(path: Path, run: Run, finding_id: str | int) -> Comparison:
    """Return the two circuits a finding compares; raise if it compares none."""
    finding = query.finding_by_id(run, finding_id)
    target = finding.target
    other = target.compared_with if target is not None else None
    if target is None or other is None:
        raise QisDebugError(f"finding {finding.id} ({finding.rule}) does not compare two circuits")
    other_path = Path(other.run) if other.run else path
    other_run = load(other_path) if other.run else run
    after_length = other.own_length or _length(run, target.program)
    own = (target.op_start, target.op_end if target.op_end is not None else target.op_start)
    before = _side(_title(other, other_path), (other_path, other_run), other.program, other.length)
    after = _side(
        "this run" if other.run else "transpiled", (path, run), target.program, after_length
    )
    if other.op is not None:
        before.target = (other.op, other.op)
    if own[0] is not None and own[1] is not None:
        after.target = (own[0], own[1])
    aligned = _aligned(before.program, after.program) if other.run else None
    return Comparison(
        finding=finding.id,
        rule=finding.rule,
        message=finding.message,
        before=before,
        after=after,
        aligned=aligned,
        start=_start(finding, other, (before.length, after.length)),
        distance=_distance(before, after),
    )


def pair_state(
    compared: Comparison,
    uptos: tuple[int, int],
    top_k: int = query.DEFAULT_TOP_K,
    still_wanted: Callable[[], bool] = lambda: True,
) -> PairState:
    """Return the states after ``uptos`` instructions of the two sides (baseline side first)."""
    before, first = _state(compared.before, uptos[0], top_k, still_wanted)
    after, second = _state(compared.after, uptos[1], top_k, still_wanted)
    pair = PairState(before=before, after=after)
    if first is None or second is None:
        pair.note = "the states cannot both be computed here"
    elif len(first) != len(second):
        pair.note = (
            "the two circuits are on different numbers of qubits (the transpiled one on the "
            "device's), so compare their outcomes instead"
        )
    else:
        pair.fidelity = float(abs(np.vdot(first, second)) ** 2)
    return pair


def _state(
    side: Side, upto: int, top_k: int, still_wanted: Callable[[], bool]
) -> tuple[query.StateView, Amplitudes | None]:
    """Return one side's state after ``upto`` instructions, and the whole state if it has one."""
    upto = max(0, min(upto, side.length))
    program_id = side.program.program.id
    view = query.StateView(program=program_id, upto_op=upto)
    found = query.amplitudes(load(Path(side.run)), program_id, upto, still_wanted)
    if isinstance(found, Skip):
        return view.model_copy(update={"skipped": found.reason}), None
    return query.summarize_state(view, found, top_k), found


def load(path: Path) -> Run:
    """Return the run at ``path``, read once while the file is unchanged.

    The same object comes back each time, so the states stepped through on
    a side are kept between cursor moves.
    """
    key = str(path.resolve())
    try:
        stamp = path.stat().st_mtime_ns
    except OSError as error:
        raise QisDebugError(f"the run {path} is not there any more") from error
    with _RUNS_LOCK:
        cached = _RUNS.get(key)
        if cached is not None and cached[0] == stamp:
            return cached[1]
        run = query.load(path)[1]
        if len(_RUNS) >= MAX_CACHED_RUNS:
            _RUNS.pop(next(iter(_RUNS)))
        _RUNS[key] = (stamp, run)
        return run


def _title(other: ComparedWith, other_path: Path) -> str:
    """Return the heading of the other side: ``baseline (file.qdrun)`` or ``as built``."""
    return f"{other.label} ({other_path.name})" if other.run else other.label


def _length(run: Run, program_id: str) -> int:
    """Return how many instructions a program has now."""
    return len(query.program(run, program_id).ops)


def _side(title: str, where: tuple[Path, Run], program_id: str, length: int) -> Side:
    """Return one side: the program cut to its first ``length`` instructions, and its outcomes."""
    path, run = where
    view = query.program(run, program_id)
    length = min(length, len(view.ops))
    cut = view.model_copy(
        update={
            "ops": view.ops[:length],
            "layers": [kept for layer in view.layers if (kept := [i for i in layer if i < length])],
            "groups": [
                g.model_copy(update={"op_end": min(g.op_end, length - 1)})
                for g in view.groups
                if g.op_start < length
            ],
            "stops": [s for s in view.stops if s.upto <= length],
        }
    )
    side = Side(title=title, run=str(path), program=cut, length=length)
    found = query.outcomes(run, program_id, length)
    if isinstance(found, Skip):
        side.outcomes_skipped = found.reason
    else:
        ranked = sorted(found.items(), key=lambda item: (-item[1], item[0]))
        side.outcomes = [(k, float(v)) for k, v in ranked[:TOP_OUTCOMES] if v > 1e-12]
    return side


def _aligned(before: query.ProgramView, after: query.ProgramView) -> list[int]:
    """Return, for each position in ``after``, the matching position in ``before``.

    Inside a stretch of equal gates the two move together; inside an edit
    the baseline waits at the edit's start until this side has passed it.
    """
    keys_before = [(op.name, tuple(op.qubits), tuple(op.clbits)) for op in before.ops]
    keys_after = [(op.name, tuple(op.qubits), tuple(op.clbits)) for op in after.ops]
    matcher = difflib.SequenceMatcher(a=keys_before, b=keys_after, autojunk=False)
    mapping = [0] * (len(after.ops) + 1)
    for tag, a_start, a_end, b_start, b_end in matcher.get_opcodes():
        for position in range(b_start, b_end + 1):
            if tag == "equal":
                mapping[position] = a_start + position - b_start
            else:
                mapping[position] = a_end if position == b_end else a_start
    return mapping


def _start(finding: Finding, other: ComparedWith, lengths: tuple[int, int]) -> tuple[int, int]:
    """Return where the cursors start: just after the finding's instruction, else at the ends."""
    target = finding.target
    if target is None or target.op_end is None or other.op is None:
        return lengths
    return min(other.op + 1, lengths[0]), min(target.op_end + 1, lengths[1])


def _distance(before: Side, after: Side) -> float | None:
    """Return the total variation distance between the two sides' outcomes, if both are known."""
    if before.outcomes_skipped or after.outcomes_skipped:
        return None
    first, second = dict(before.outcomes), dict(after.outcomes)
    keys = set(first) | set(second)
    return 0.5 * sum(abs(first.get(k, 0.0) - second.get(k, 0.0)) for k in keys)


SUMMARY_OUTCOMES = 8
SUMMARY_TOP_K = 4


class SideSummary(BaseModel):
    """One side of a comparison in brief, for the CLI and agents."""

    title: str
    run: str
    program: str
    length: int
    op: query.OpView | None = None
    outcomes: list[tuple[str, float]] = Field(default_factory=list)
    outcomes_skipped: str | None = None
    state: query.StateView


class ComparisonSummary(BaseModel):
    """A finding's two circuits in brief: the gate on each side, outcomes, and the states there.

    The states are taken where the cursors start (just after the finding's
    gate on each side, or at the ends), the point where the circuits part.
    """

    rule: str
    before: SideSummary
    after: SideSummary
    distance: float | None = None
    fidelity: float | None = None
    note: str | None = None


def summary(path: Path, run: Run, finding_id: str | int) -> ComparisonSummary | None:
    """Return a finding's comparison in brief, or None if it compares no second circuit."""
    finding = query.finding_by_id(run, finding_id)
    if finding.target is None or finding.target.compared_with is None:
        return None
    compared = comparison(path, run, finding.id)
    pair = pair_state(compared, compared.start, SUMMARY_TOP_K)
    return ComparisonSummary(
        rule=compared.rule,
        before=_brief(compared.before, pair.before),
        after=_brief(compared.after, pair.after),
        distance=compared.distance,
        fidelity=pair.fidelity,
        note=pair.note,
    )


def _brief(side: Side, state: query.StateView) -> SideSummary:
    """Return one side in brief: its circuit's name and length, its marked gate and outcomes."""
    record = side.program.program
    op = side.program.ops[side.target[0]] if side.target and side.target[0] < side.length else None
    return SideSummary(
        title=side.title,
        run=side.run,
        program=record.name or record.id,
        length=side.length,
        op=op,
        outcomes=side.outcomes[:SUMMARY_OUTCOMES],
        outcomes_skipped=side.outcomes_skipped,
        state=state,
    )
