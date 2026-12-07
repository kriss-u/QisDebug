"""Analysing a run file: running the checks and writing the findings back.

Analysis never runs in the user's program. Three things start it, and
whichever arrives first does the work:

1. a detached ``python -m qisdebug.core.analyzer RUN`` process the session
   starts when it ends (:func:`spawn_detached`);
2. the ``qisdebug run`` parent process, after the script exits;
3. any reader (``qisdebug show``, the GUI, MCP) that finds the run not yet
   analysed (:func:`ensure_analyzed`).

An analyzer claims a run by creating ``<run>.analyzing`` exclusively, holding
its process id. A second analyzer that finds a live claim waits for it; a
claim whose process is gone is taken over. That fallback is why the detached
process is only a speed-up: CI runners and containers may kill it, but the
next read produces the findings.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from importlib import metadata
from pathlib import Path

from .._runtime import is_wasm
from . import runfile
from .adapter import load_adapter
from .budget import Budget
from .checks import Baseline, CheckContext, RunIndex, run_checks
from .config import Config
from .errors import QisDebugError, RunNotFoundError
from .model import AnalysisState, Run
from .redact import Redactor

CLAIM_SUFFIX = ".analyzing"
POLL_SECONDS = 0.2


def _claim_path(path: Path) -> Path:
    return path.with_name(path.name + CLAIM_SUFFIX)


def _process_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if is_wasm():
        return pid == os.getpid()
    if sys.platform == "win32":
        result = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/NH"], capture_output=True, text=True, check=False
        )
        return str(pid) in result.stdout
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _try_claim(path: Path) -> bool:
    claim = _claim_path(path)
    try:
        descriptor = os.open(claim, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        try:
            owner = int(claim.read_text(encoding="utf-8").strip() or 0)
        except (OSError, ValueError):
            owner = 0
        if _process_alive(owner):
            return False
        claim.unlink(missing_ok=True)
        return _try_claim(path)
    with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
        handle.write(str(os.getpid()))
    return True


def _release(path: Path) -> None:
    _claim_path(path).unlink(missing_ok=True)


@contextmanager
def claim_if_idle(path: Path) -> Iterator[bool]:
    """Take the run's writer claim without waiting for a running analysis."""
    claimed = _try_claim(path)
    try:
        yield claimed
    finally:
        if claimed:
            _release(path)


def is_running(path: Path) -> bool:
    """Return whether a live analyzer holds the claim on ``path``."""
    claim = _claim_path(path)
    try:
        owner = int(claim.read_text(encoding="utf-8").strip() or 0)
    except (OSError, ValueError):
        return False
    return _process_alive(owner)


def analyze(path: Path, *, force: bool = False, config: Config | None = None) -> Run:
    """Run every check on the run at ``path``, write the findings back, and return the run."""
    run = runfile.read(path)
    if run.manifest.analysis.state == "done" and not force:
        return run
    while not _try_claim(path):
        time.sleep(POLL_SECONDS)
        run = runfile.read(path)
        if run.manifest.analysis.state == "done" and not force:
            return run
    resolved = Config.from_env(config)
    redactor = Redactor(resolved.redact_patterns)
    started = time.time()
    try:
        run = runfile.read(path)
        adapter = load_adapter(run.manifest.adapter)
        context = CheckContext(
            run=run,
            index=RunIndex(run),
            adapter=adapter,
            budget=Budget(resolved),
            ignore_bounds=resolved.ignore_bounds,
        )
        _attach_baseline(context, resolved.baseline)
        checked = run_checks(context)
        coverage = run.coverage.model_copy(
            update={"checks": checked.coverage, "examined": checked.places}
        )
        state = AnalysisState(state="done", pid=os.getpid(), started=started, version=_version())
        run = run.model_copy(
            update={"findings": checked.findings, "ignored": checked.ignored, "coverage": coverage}
        )
    except Exception as error:  # a failed analysis is recorded, so readers can say why
        state = AnalysisState(
            state="failed",
            pid=os.getpid(),
            started=started,
            version=_version(),
            error=f"{type(error).__name__}: {error}"[:300],
        )
    try:
        run = run.model_copy(
            update={"manifest": run.manifest.model_copy(update={"analysis": state})}
        )
        if not path.exists():
            raise RunNotFoundError(f"no run file at {path}")
        runfile.replace(run, path, redactor)
    finally:
        _release(path)
    return run


def _attach_baseline(context: CheckContext, baseline: Path | None) -> None:
    """Load the baseline run into ``context``, or note why it could not be read."""
    if baseline is None:
        return
    context.baseline = Baseline(label=baseline.name, path=str(baseline.resolve()))
    if not baseline.exists():
        context.baseline.problem = (
            f"no baseline at {baseline}; save one with `qisdebug run --save-baseline`"
        )
        return
    try:
        context.baseline.run = runfile.read(baseline)
    except QisDebugError as error:
        context.baseline.problem = f"could not read the baseline: {error}"


def ensure_analyzed(path: Path) -> Run:
    """Return the run at ``path`` with findings, analysing it here if no one else has."""
    run = runfile.read(path)
    if run.manifest.analysis.state == "done":
        return run
    while is_running(path):
        time.sleep(POLL_SECONDS)
    run = runfile.read(path)
    if run.manifest.analysis.state == "done":
        return run
    return analyze(path)


def spawn_detached(path: Path) -> subprocess.Popen[bytes] | None:
    """Start ``python -m qisdebug.core.analyzer path`` in its own process session; return it."""
    log = path.with_name(path.name + ".analyze.log")
    flags = 0
    if sys.platform == "win32":
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(
            subprocess, "CREATE_NEW_PROCESS_GROUP", 0
        )
    environment = {k: v for k, v in os.environ.items() if k not in ("QISDEBUG", "QISDEBUG_PID")}
    try:
        with open(log, "wb") as output:
            return subprocess.Popen(  # pylint: disable=consider-using-with
                # The analyzer must outlive this process, so it is deliberately not waited on.
                [sys.executable, "-m", "qisdebug.core.analyzer", str(path)],
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
                env=environment,
                close_fds=True,
                start_new_session=sys.platform != "win32",
                creationflags=flags,
            )
    except OSError:
        return None


def _version() -> str:
    try:
        return metadata.version("qisdebug")
    except metadata.PackageNotFoundError:
        return "unknown"


def main(argv: list[str]) -> int:
    """Analyse each run path in ``argv``; return 0 if every analysis finished."""
    failures = 0
    for argument in argv:
        run = analyze(Path(argument))
        if run.manifest.analysis.state != "done":
            failures += 1
            print(
                f"qisdebug: analysis of {argument} failed: {run.manifest.analysis.error}",
                file=sys.stderr,
            )
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
