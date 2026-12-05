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

import importlib.util
import io
import os
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime
from collections.abc import Callable
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from .._runtime import interpreter_state, is_wasm
from . import analyzer, query, recordings, runfile
from .catalogue import info
from .errors import ExtraMissingError, QisDebugError
from .model import (
    GROUP_ORDER,
    GROUP_TITLES,
    AnalysisState,
    Coverage,
    Finding,
    Run,
    group_of,
)
from .source import file_digest

@dataclass(frozen=True)
class ChildRun:
    """The CLI's exit code and the file it selected for this invocation."""

    exit_code: int
    path: Path | None


@dataclass(frozen=True)
class TrashedRuns:
    """Which selected recordings moved, and which could not be moved."""

    moved: list[str]
    errors: list[str]
    baseline: str | None
    recovery: str


_SYSTEM_RECOVERY = "the system trash"
_LOCAL_RECOVERY = "the .trash folder in the runs directory"


def _system_trash() -> Callable[[str], None] | None:
    if is_wasm():
        return None
    try:
        from send2trash import send2trash
    except ImportError:
        return None
    return send2trash


def trash_recovery() -> str:
    """Describe the recovery location before the user confirms a batch."""
    return _SYSTEM_RECOVERY if _system_trash() is not None else _LOCAL_RECOVERY


def _local_trash(directory: Path) -> Callable[[str], None]:
    trash = directory / ".trash"
    try:
        trash.mkdir(exist_ok=True)
        if trash.is_symlink():
            raise OSError("the run trash is a symbolic link")
        batch = Path(tempfile.mkdtemp(prefix="runs-", dir=trash))
    except OSError as error:
        raise QisDebugError(f"Could not open the run trash: {error}") from error

    def move(filename: str) -> None:
        path = Path(filename)
        path.replace(batch / path.name)

    return move


def trash_runs(current: Path, ids: list[str]) -> TrashedRuns:
    """Move selected runs other than the open one to a recoverable trash location."""
    directory = current.parent.resolve()
    candidates = {
        query.run_id(path): path for path in runfile.recent_paths(directory)
        if path.is_file() and not path.is_symlink()
    }
    selected = list(dict.fromkeys(ids))
    if not selected or any(ref not in candidates for ref in selected):
        raise QisDebugError("Select recordings that are still in this runs directory.")
    if query.run_id(current) in selected:
        raise QisDebugError("Open a different run before moving the current run to trash.")
    send_to_trash = _system_trash()
    recovery = _SYSTEM_RECOVERY
    if send_to_trash is None:
        send_to_trash = _local_trash(directory)
        recovery = _LOCAL_RECOVERY

    moved, errors = [], []
    for ref in selected:
        path = candidates[ref]
        try:
            with analyzer.claim_if_idle(path) as claimed:
                if not claimed:
                    errors.append(f"{ref} is being analysed")
                    continue
                send_to_trash(str(path))
                moved.append(ref)
        except OSError as error:
            errors.append(f"{ref}: {error.strerror or str(error)}")
    baseline = os.environ.get("QISDEBUG_BASELINE")
    if baseline is not None and Path(baseline).resolve() in {candidates[ref] for ref in moved}:
        os.environ.pop("QISDEBUG_BASELINE", None)
        baseline = None
    return TrashedRuns(moved, errors, baseline, recovery)


Runner = Callable[[list[str], Path], int | ChildRun]
View = Literal["gui", "tui"]


@dataclass
class Latest:
    """The position whose state a view wants now; work for any other stops early.

    A view calls :meth:`want` for each state it asks for and passes the
    result to :func:`.query.state` as ``still_wanted``. Requests for the
    same position (the window's state and Bloch spheres) stay wanted
    together; once the cursor moves, the older ones stop at their next
    instruction and keep what they computed.
    """

    position: tuple[str, int] | None = None

    def want(self, program: str, upto: int) -> Callable[[], bool]:
        """Mark ``(program, upto)`` as wanted; return whether it still is, as a function."""
        position = (program, upto)
        self.position = position
        return lambda: self.position == position


class ProgramSummary(BaseModel):
    """One circuit of a run, as a circuit picker lists it."""

    id: str
    name: str | None = None
    num_qubits: int
    num_clbits: int
    ops: int
    executed: bool
    transpiled: bool = False


class CheckRow(BaseModel):
    """One check as the Coverage tab shows it: id, name, what it looks for, and its status."""

    rule: str
    title: str
    summary: str
    status: str
    places: list[str] = Field(default_factory=list)


class CheckGroup(BaseModel):
    """One group of checks, titled, for the Coverage tab."""

    group: str
    title: str
    checks: list[CheckRow] = Field(default_factory=list)


def grouped_checks(coverage: Coverage) -> list[CheckGroup]:
    """Return every check's row, grouped (structure, what ran, results, expectations)."""
    found = []
    for group in GROUP_ORDER:
        rows = [
            CheckRow(
                rule=rule,
                title=info(rule).title,
                summary=info(rule).summary,
                status=status,
                places=[f"{at.file}:{at.line}" for at in coverage.examined.get(rule, [])],
            )
            for rule, status in sorted(coverage.checks.items())
            if group_of(rule) == group
        ]
        if rows:
            found.append(CheckGroup(group=group, title=GROUP_TITLES[group], checks=rows))
    return found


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
    ignored: int = 0
    findings: list[Finding] = Field(default_factory=list)
    coverage: Coverage
    checks_by_group: list[CheckGroup] = Field(default_factory=list)
    group_titles: dict[str, str] = Field(default_factory=lambda: dict(GROUP_TITLES))
    programs: list[ProgramSummary] = Field(default_factory=list)
    files: list[str] = Field(default_factory=list)
    can_rerun: bool = False
    rerun_refused: str | None = None
    baseline: str | None = None
    raised: str | None = None

    @property
    def analysing(self) -> bool:
        """Whether analysis has not finished yet (it may still fail)."""
        return self.analysis.state in ("pending", "running")


def has_display() -> bool:
    """Return whether a window can open here: not over SSH without a forwarded display."""
    forwarded = bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
    if sys.platform.startswith("linux"):
        return forwarded
    if sys.platform == "darwin" and (os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY")):
        return forwarded
    return True


def open_view(path: Path, kind: View) -> int:
    """Show the run at ``path`` in the window or the terminal view; return when it is closed.

    Native views run in child processes. On WebAssembly the browser host's
    window provider displays the GUI in the current interpreter.
    """
    if is_wasm():
        if kind != "gui":
            raise QisDebugError("Use --gui to open an interactive view in this Python environment.")
        gui = importlib.import_module("qisdebug.gui")
        if not gui.available():
            raise QisDebugError(
                "The graphical view needs a window provider in this Python environment."
            )
        with interpreter_state(view_environment()):
            analyzer.ensure_analyzed(path)
            gui.open_window(path)
        return 0
    if kind == "gui":
        if importlib.util.find_spec("webview") is None:
            raise ExtraMissingError("gui", "the qisdebug window")
        if not has_display():
            raise QisDebugError(
                "no display to open a window on (an SSH session without a forwarded display?); "
                "use the terminal view (tui) instead"
            )
    elif importlib.util.find_spec("textual") is None:
        raise ExtraMissingError("tui", "the qisdebug terminal view")
    command = [sys.executable, "-m", f"qisdebug.{kind}", str(path)]
    return subprocess.run(command, env=view_environment(), check=False).returncode


# Settings a view needs for the analysis it may do itself; every other
# QISDEBUG_* variable is dropped so the view does not record.
VIEW_SETTINGS = ("QISDEBUG_BASELINE",)


def view_environment() -> dict[str, str]:
    """Return the environment a view process starts with.

    Recording variables are removed (the view must not record itself), but
    the baseline stays: the view may analyse the run before anything else
    does, and without it E2 would compare with nothing.
    """
    return {
        k: v
        for k, v in os.environ.items()
        if not k.startswith("QISDEBUG") or k in VIEW_SETTINGS
    }


def when_text(started: float, now: float | None = None) -> str:
    """Return when a run started, in words: ``Today 1:10:13 PM``, ``Yesterday 9:42 AM``.

    Older runs read ``Mar 2, 9:05 AM``, with the year when it is not this one.

    ``now`` (seconds since the epoch) is for tests; it defaults to the clock.
    """
    moment = datetime.fromtimestamp(started)
    today = datetime.fromtimestamp(now if now is not None else time.time()).date()
    days = (today - moment.date()).days
    if days == 0:
        return f"Today {_clock(moment, seconds=True)}"
    if days == 1:
        return f"Yesterday {_clock(moment)}"
    year = "" if moment.year == today.year else f" {moment.year}"
    return f"{moment:%b} {moment.day}{year}, {_clock(moment)}"


def _clock(moment: datetime, seconds: bool = False) -> str:
    """Return a 12-hour time, ``1:10 PM`` (``1:10:13 PM`` with seconds), without a leading 0."""
    hour = moment.hour % 12 or 12
    tail = f":{moment:%S}" if seconds else ""
    return f"{hour}:{moment:%M}{tail} {'AM' if moment.hour < 12 else 'PM'}"


def ago_text(started: float, now: float | None = None) -> str:
    """Return how long ago a run started: ``just now``, ``4 min ago``, ``3 h ago``."""
    gone = max(0.0, (now if now is not None else time.time()) - started)
    if gone < 45:
        return "just now"
    if gone < 3600:
        return f"{round(gone / 60)} min ago"
    if gone < 86400:
        return f"{round(gone / 3600)} h ago"
    return f"{round(gone / 86400)} days ago"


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


def run_child(command: list[str], cwd: Path) -> ChildRun:
    """Run the CLI in ``cwd`` and get the file it saved or reused."""
    with tempfile.TemporaryDirectory(prefix="qisdebug-rerun-") as scratch:
        report = Path(scratch) / "recording-path"
        environment = {**os.environ, recordings.RESULT_VARIABLE: str(report)}
        if is_wasm():
            cli = importlib.import_module("qisdebug.cli.main")
            with (
                interpreter_state(environment, cwd), redirect_stdout(io.StringIO()),
                redirect_stderr(io.StringIO()),
            ):
                code = cli.main(command[3:])
        else:
            code = subprocess.run(
                command, cwd=cwd, env=environment, capture_output=True, check=False
            ).returncode
        path = Path(report.read_text(encoding="utf-8")) if report.is_file() else None
        return ChildRun(code, path)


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
    outputs = {t.output for t in run.transpiles if t.output}
    for program_id in outputs:
        if not lengths.get(program_id):
            lengths[program_id] = len(query.transpiled_ops(run, program_id))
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
        ignored=len(run.ignored),
        findings=query.findings(run),
        coverage=query.coverage(run),
        checks_by_group=grouped_checks(query.coverage(run)),
        programs=[
            ProgramSummary(
                id=p.id,
                name=p.name,
                num_qubits=p.num_qubits,
                num_clbits=p.num_clbits,
                ops=lengths.get(p.id, 0),
                executed=p.id in executed,
                transpiled=p.id in outputs,
            )
            for p in run.programs
        ],
        files=files,
        can_rerun=reason is None,
        rerun_refused=reason,
        baseline=os.environ.get("QISDEBUG_BASELINE") or None,
        raised=run.manifest.raised.describe() if run.manifest.raised else None,
    )


def overview(path: Path) -> Overview:
    """Return the overview of the run file at ``path`` without analysing it."""
    return summarize(path, runfile.read(path))


def source_instruction_kinds(run: Run, file: str, lines: set[int]) -> dict[int, list[str]]:
    """Return which source lines recorded measurements or other instructions."""
    found: dict[int, set[str]] = {}
    for op in run.ops:
        if op.at is not None and op.at.file == file and op.at.line in lines:
            kind = "measurement" if op.name == "measure" else "instruction"
            found.setdefault(op.at.line, set()).add(kind)
    return {line: sorted(kinds) for line, kinds in found.items()}


def use_baseline(path: Path, baseline: Path) -> Overview:
    """Analyse the run at ``path`` again, compared with ``baseline`` (E2); return its overview.

    The baseline also goes in ``QISDEBUG_BASELINE`` for the rest of this
    process, so a rerun from the view compares with it too.
    """
    os.environ["QISDEBUG_BASELINE"] = str(baseline.resolve())
    return summarize(path, analyzer.analyze(path, force=True))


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


def source_changed(run: Run) -> bool:
    """Check whether a file in this recording changed on disk."""
    hashes = dict(run.manifest.source_hashes)
    if not hashes:
        for op in run.ops:
            for location in (op.at, *op.callers):
                if location is not None and location.sha256:
                    hashes.setdefault(location.file, location.sha256)
    cwd = Path(run.manifest.cwd)
    for name, recorded in hashes.items():
        current = file_digest(cwd / name)
        if current is not None and current != recorded:
            return True
    return False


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
    result = runner(command, Path(run.manifest.cwd))
    if isinstance(result, ChildRun) and result.path is not None and result.path.is_file():
        return result.path, result.exit_code
    code = result.exit_code if isinstance(result, ChildRun) else result
    new = [p for p in directory.glob(f"*{runfile.SUFFIX}") if p.name not in before]
    if not new:
        raise QisDebugError(f"the rerun exited {code} without writing a run file")
    return max(new, key=lambda p: (p.stat().st_mtime_ns, p.name)), code
