"""What the two interactive surfaces share: a run's overview, newer runs and rerun.

The window and the terminal view both follow one cursor over a run, and
both need the same few things that are not a single ``core.query`` call:
an overview that can be shown before analysis has finished, the runs of the
same script recorded since, and running the script again. They live here so
that the two surfaces cannot drift apart.

``overview`` reads the run file as it is and never analyses it, so a surface
can open at once and say "analysing"; ``analysed_overview`` waits for (or
does) the analysis first.
"""

from __future__ import annotations

import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel, Field

from . import analyzer, query, runfile
from .errors import QisDebugError
from .model import AnalysisState, Coverage, Finding, Run

Runner = Callable[[list[str], Path], int]


class ProgramSummary(BaseModel):
    """One circuit of a run, as a circuit picker lists it."""

    id: str
    name: str | None = None
    num_qubits: int
    num_clbits: int
    ops: int
    executed: bool


class Overview(BaseModel):
    """Everything a surface shows before the user picks anything."""

    run_id: str
    path: str
    script: str | None = None
    started: float
    started_by: str
    analysis: AnalysisState
    problems: int = 0
    warnings: int = 0
    findings: list[Finding] = Field(default_factory=list)
    coverage: Coverage
    programs: list[ProgramSummary] = Field(default_factory=list)
    files: list[str] = Field(default_factory=list)
    can_rerun: bool = False
    rerun_refused: str | None = None

    @property
    def analysing(self) -> bool:
        """Whether analysis has not finished yet (it may still fail)."""
        return self.analysis.state in ("pending", "running")


def open_from_arguments(opener: Callable[[Path], None], argv: list[str]) -> int:
    """Open the run named by ``argv[0]`` (the newest if none) with ``opener``; return an exit code.

    This is the whole of ``python -m qisdebug.gui`` and ``python -m qisdebug.tui``.
    """
    try:
        opener(query.resolve_run(argv[0] if argv else None))
    except QisDebugError as error:
        print(f"qisdebug: {error}", file=sys.stderr)
        return 2
    return 0


def run_child(command: list[str], cwd: Path) -> int:
    """Run ``command`` in ``cwd`` with its output discarded and return its exit code."""
    completed = subprocess.run(command, cwd=cwd, capture_output=True, check=False)
    return completed.returncode


def summarize(path: Path, run: Run) -> Overview:
    """Return the overview of ``run``, read from ``path``, in whatever state it is."""
    problems = sum(f.severity == "problem" for f in run.findings)
    executed = {item.program for e in run.executions for item in e.items}
    lengths: dict[str, int] = {}
    files: list[str] = []
    for op in run.ops:
        lengths[op.program] = lengths.get(op.program, 0) + 1
        if op.at is not None and op.at.file not in files:
            files.append(op.at.file)
    reason = rerun_refusal(run)
    return Overview(
        run_id=query.run_id(path),
        path=str(path),
        script=run.manifest.script,
        started=run.manifest.started,
        started_by=run.manifest.started_by,
        analysis=run.manifest.analysis,
        problems=problems,
        warnings=len(run.findings) - problems,
        findings=query.findings(run),
        coverage=query.coverage(run),
        programs=[
            ProgramSummary(
                id=p.id,
                name=p.name,
                num_qubits=p.num_qubits,
                num_clbits=p.num_clbits,
                ops=lengths.get(p.id, 0),
                executed=p.id in executed,
            )
            for p in run.programs
        ],
        files=files,
        can_rerun=reason is None,
        rerun_refused=reason,
    )


def overview(path: Path) -> Overview:
    """Return the overview of the run file at ``path`` without analysing it."""
    return summarize(path, runfile.read(path))


def analysed_overview(path: Path) -> Overview:
    """Return the overview of the run at ``path`` once its analysis has finished."""
    return summarize(path, analyzer.ensure_analyzed(path))


def newer_runs(path: Path, run: Run) -> list[query.RunSummary]:
    """Return runs of the same script, from the same directory, recorded after ``run``."""
    return [
        r
        for r in query.runs(path.parent)
        if r.started > run.manifest.started
        and (r.script, r.cwd) == (run.manifest.script, run.manifest.cwd)
    ]


def rerun_refusal(run: Run) -> str | None:
    """Return why ``run`` cannot be run again, or None if it can."""
    if run.manifest.script is None:
        return "the run was not recorded from a script"
    if any("[REDACTED" in arg for arg in run.manifest.argv):
        return "the script's arguments held a secret, which the run file does not keep"
    if not (Path(run.manifest.cwd) / run.manifest.script).exists():
        return f"{run.manifest.script} is not in {run.manifest.cwd} any more"
    return None


def rerun(path: Path, run: Run, runner: Runner = run_child) -> tuple[Path, int]:
    """Run ``run``'s script again with ``qisdebug run``; return the new run file and exit code.

    The command is ``python -m qisdebug.cli run``: ``python -m qisdebug`` is
    the recorder's own entry, which would take ``run`` for the script.

    The script runs in the directory it first ran in, with the arguments the
    run file kept, and its run file goes next to ``path``.
    """
    reason = rerun_refusal(run)
    if reason is not None or run.manifest.script is None:
        raise QisDebugError(reason or "the run has no script")
    directory = path.parent
    before = {p.name for p in directory.glob(f"*{runfile.SUFFIX}")}
    command = [
        sys.executable,
        "-m",
        "qisdebug.cli",
        "run",
        "--dir",
        str(directory),
        run.manifest.script,
        *run.manifest.argv,
    ]
    code = runner(command, Path(run.manifest.cwd))
    new = [p for p in directory.glob(f"*{runfile.SUFFIX}") if p.name not in before]
    if not new:
        raise QisDebugError(f"the rerun exited {code} without writing a run file")
    return max(new, key=lambda p: p.stat().st_mtime), code
