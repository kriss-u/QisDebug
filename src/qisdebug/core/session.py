"""The one recording session a process can have.

:func:`start` loads the SDK adapter and installs its hooks; :func:`end`
removes them, builds the run, writes it to one ``.qdrun`` file and prints
where it went. A session that is never ended explicitly is ended by an exit
handler, and by a ``SIGTERM`` handler when the program has none of its own,
so a run killed by a timeout still leaves its file behind.

Native scripts normally delegate analysis to a detached analyzer, the
``qisdebug run`` parent or the first reader. Embedded WebAssembly runtimes
analyse in place. ``Config.raise_on_assert`` also analyses in place so that
:func:`end` can raise :class:`~.errors.AssertionFailedError` immediately.
"""

from __future__ import annotations

import atexit
import os
import signal
import sys
import threading
import time
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path
from types import FrameType
from typing import Literal, NamedTuple

from .._runtime import is_wasm
from . import patches, recordings, runfile
from .adapter import DEFAULT_ADAPTER, Adapter, InstallReport, load_adapter
from .config import Config
from .errors import AssertionFailedError, QisDebugError
from .model import Manifest, ScriptError
from .recorder import Recorder
from .redact import Redactor
from .source import SourceLocator

StartedBy = Literal["start", "env", "run"]
REPORT_VARIABLE = "QISDEBUG_RUN_REPORT"
ANALYZE_VARIABLE = "QISDEBUG_ANALYZE"

_lock = threading.RLock()


@dataclass
class _ProcessState:
    """The process-wide session slot; one session per process is the design."""

    active: Session | None = None
    handlers_installed: bool = False


_STATE = _ProcessState()


def _package_version() -> str:
    try:
        return metadata.version("qisdebug")
    except metadata.PackageNotFoundError:
        return "unknown"


class Origin(NamedTuple):
    """How a session was started, which adapter module recorded it, and the run's name.

    Only qisdebug's own starters set it: the startup hook (``started_by``),
    the pytest plugin (``name``, the test id) and tests (a fake adapter).
    """

    started_by: StartedBy = "start"
    adapter_module: str = DEFAULT_ADAPTER
    name: str | None = None


class _Finished(NamedTuple):
    saved: recordings.Saved
    target: Path


class Session:
    """A recording in progress: its configuration, recorder and adapter."""

    def __init__(self, config: Config, origin: Origin, adapter: Adapter) -> None:
        cwd = Path.cwd()
        run_dir = config.run_dir if config.run_dir.is_absolute() else cwd / config.run_dir
        self.config = config.model_copy(update={"run_dir": run_dir})
        self.origin = origin
        self.recorder = Recorder()
        self.locator = SourceLocator(self.config, cwd)
        self.adapter = adapter
        self.report = InstallReport()
        self.raised: ScriptError | None = None

    def install(self) -> None:
        """Install the adapter's hooks and record which layers attached."""
        self.report = self.adapter.install(self.recorder, self.locator, self.config)
        self.recorder.set_hooks(self.report.hooks, self.report.missing)

    def finish(self, exit_code: int | None = None) -> _Finished:
        """Remove the hooks and finish the recording or hand it to the CLI parent."""
        try:
            self.adapter.uninstall()
        finally:
            for name in patches.restore_all():
                self.recorder.hook_error("restore", RuntimeError(f"could not restore {name}"))
        redactor = Redactor(self.config.redact_patterns)
        manifest = self._manifest(redactor)
        if exit_code is not None:
            manifest.exit_code = exit_code
        manifest.source_hashes = {
            file: digest
            for file, digest in self.locator.fingerprints(manifest.script).items()
            if redactor.scrub_text(file) == file
        }
        run = self.recorder.build_run(manifest, self.locator.ignores)
        recordings.identify(run, self.origin.name, self.config, redactor)
        target = self._run_path()
        stage = os.environ.get(recordings.STAGE_VARIABLE)
        if stage and exit_code is None:
            return _Finished(recordings.Saved(runfile.write(run, Path(stage), redactor)), target)
        saved = recordings.save(run, target, redactor)
        return _Finished(saved, saved.path)

    def _manifest(self, redactor: Redactor) -> Manifest:
        script = sys.argv[0] if sys.argv and sys.argv[0] not in ("", "-c") else None
        return Manifest(
            qisdebug=_package_version(),
            python=sys.version.split()[0],
            sdk=self.adapter.name,
            adapter=self.origin.adapter_module,
            sdk_version=self.adapter.sdk_version(),
            extras=self.adapter.extras(),
            script=self.locator.display_path(script) if script else None,
            argv=redactor.scrub_argv(list(sys.argv[1:])),
            cwd=self.locator.cwd,
            started=self.recorder.started,
            ended=time.time(),
            started_by=self.origin.started_by,
            raised=self.raised,
            exit_code=1 if self.raised is not None else None,
        )

    def _run_path(self) -> Path:
        stamp = time.strftime("%Y-%m-%dT%H-%M-%S", time.localtime(self.recorder.started))
        millis = int((self.recorder.started % 1) * 1000)
        stem = self.origin.name or (
            Path(sys.argv[0]).stem if sys.argv and sys.argv[0] not in ("", "-c") else "session"
        )
        base = f"{stamp}-{millis:03d}-{stem}"
        path = self.config.run_dir / f"{base}{runfile.SUFFIX}"
        counter = 1
        while path.exists():
            path = self.config.run_dir / f"{base}-{counter}{runfile.SUFFIX}"
            counter += 1
        return path


def start(
    *,
    run_dir: str | os.PathLike[str] | None = None,
    config: Config | None = None,
    view: Literal["gui", "tui"] | None = None,
    origin: Origin | None = None,
) -> Session:
    """Start recording, or return the session that is already recording.

    ``origin`` is for qisdebug's own starters (see :class:`Origin`). ``view``
    opens the run in the window
    (``"gui"``) or the terminal view (``"tui"``) when recording ends, at
    :func:`end` or when the script exits, so ``python script.py`` is enough.
    A session that is already recording keeps its own settings, so under
    ``qisdebug run`` the command line decides.
    """
    with _lock:
        if _STATE.active is not None:
            return _STATE.active
        resolved = Config.from_env(config)
        if run_dir is not None:
            resolved = resolved.model_copy(update={"run_dir": Path(run_dir)})
        if view is not None:
            resolved = resolved.model_copy(update={"view": view})
        origin = origin or Origin()
        session = Session(resolved, origin, load_adapter(origin.adapter_module))
        session.install()
        _STATE.active = session
        _install_exit_handlers()
        return session


def end(*, error: BaseException | None = None) -> Path | None:
    """Write the run file and optionally record an uncaught error supplied by a script host."""
    if error is not None and (session := active()) is not None:
        session.raised = _script_error(error, session.locator)
    return stop(os.environ.get(ANALYZE_VARIABLE, "background"))


def stop(analysis: str, show: bool = True, *, exit_code: int | None = None) -> Path | None:
    """End the session like :func:`end`, with ``analysis`` in place of ``QISDEBUG_ANALYZE``.

    ``"background"`` starts the analyzer, in place on WebAssembly. Other values
    leave the run for whoever reads it first. With ``show`` and a ``view`` in the
    session's config, the run then opens in that view, and this returns when
    it is closed; not under ``qisdebug run`` (``"parent"``), whose command
    line opens any view itself.
    """
    with _lock:
        session, _STATE.active = _STATE.active, None
    if session is None:
        return None
    finished = session.finish(exit_code)
    path, reused = finished.saved
    report = os.environ.get(REPORT_VARIABLE)
    if report:
        Path(report).write_text(str(finished.target), encoding="utf-8")
    if session.config.raise_on_assert and session.recorder.assertion_count():
        failure = _failed_assertions(path, session.config)
        _show(path, session.config, show and analysis != "parent")
        if failure is not None:
            raise failure
        return path
    if path != finished.target:
        return path
    if reused:
        print(f"qisdebug: unchanged; reusing -> {path}", file=sys.stderr)
    elif analysis == "background" and is_wasm():
        _analyze_here(path, session.config)
    elif analysis == "background":
        from .analyzer import spawn_detached

        spawn_detached(path)
        print(
            f"qisdebug: recorded -> {path}; analysing in background (qisdebug show)",
            file=sys.stderr,
        )
    else:
        print(f"qisdebug: recorded -> {path}", file=sys.stderr)
    _show(path, session.config, show and analysis != "parent")
    return path


def _analyze_here(path: Path, config: Config) -> None:
    """Complete analysis where a detached analyzer cannot run."""
    from .analyzer import analyze
    from .query import finding_text

    run = analyze(path, config=config)
    if run.manifest.raised is not None:
        print(f"qisdebug: {run.manifest.raised.describe()}", file=sys.stderr)
    if run.manifest.analysis.state == "failed":
        print(f"qisdebug: analysis failed: {run.manifest.analysis.error}", file=sys.stderr)
    elif not run.findings:
        print("qisdebug: no findings", file=sys.stderr)
    for finding in run.findings:
        print(finding_text(finding), file=sys.stderr)
    print(f"qisdebug: run file -> {path}", file=sys.stderr)


def _show(path: Path, config: Config, allowed: bool) -> None:
    """Open the run in the view ``config`` asks for; report a view that cannot open."""
    if not allowed or config.view is None:
        return
    from .viewer import open_view

    try:
        open_view(path, config.view)
    except QisDebugError as error:
        print(f"qisdebug: {error}", file=sys.stderr)


def _failed_assertions(path: Path, config: Config) -> AssertionFailedError | None:
    """Analyse ``path`` here and return the error for failed assertions (``raise_on_assert``)."""
    from .analyzer import analyze

    run = analyze(path, config=config)
    print(f"qisdebug: recorded and analysed -> {path}", file=sys.stderr)
    failed = [f for f in run.findings if f.rule == "E1"]
    if not failed:
        return None
    return AssertionFailedError(
        "\n".join(f"{f.at.file}:{f.at.line}: {f.message}" if f.at else f.message for f in failed)
    )


def discard() -> None:
    """Stop recording without writing anything."""
    with _lock:
        session, _STATE.active = _STATE.active, None
    if session is not None:
        try:
            session.adapter.uninstall()
        finally:
            patches.restore_all()


def active() -> Session | None:
    """Return the session currently recording, if any."""
    return _STATE.active


def recording() -> bool:
    """Return whether a session is recording in this process."""
    return _STATE.active is not None


def _at_exit() -> None:
    error = getattr(sys, "last_exc", None) or getattr(sys, "last_value", None)
    end(error=error if isinstance(error, BaseException) else None)


MAX_MESSAGE = 500


def _script_error(error: BaseException, locator: SourceLocator) -> ScriptError | None:
    """Record an unexpected exception and the innermost user line in its traceback."""
    if isinstance(error, (SystemExit, KeyboardInterrupt)):
        return None
    at = None
    trace = error.__traceback__
    while trace is not None:
        if locator.is_user_code(trace.tb_frame.f_code):
            at = locator.location(trace.tb_frame).model_copy(update={"line": trace.tb_lineno})
        trace = trace.tb_next
    message = str(error)
    if len(message) > MAX_MESSAGE:
        message = message[: MAX_MESSAGE - 1] + "…"
    return ScriptError(type=type(error).__name__, message=message, at=at)


def _on_sigterm(signum: int, _frame: FrameType | None) -> None:
    if _STATE.active is not None:
        stop(os.environ.get(ANALYZE_VARIABLE, "background"), show=False, exit_code=128 + signum)
    signal.signal(signum, signal.SIG_DFL)
    os.kill(os.getpid(), signum)


def _install_exit_handlers() -> None:
    if _STATE.handlers_installed:
        return
    _STATE.handlers_installed = True
    atexit.register(_at_exit)
    if is_wasm():
        return
    if threading.current_thread() is threading.main_thread() and hasattr(signal, "SIGTERM"):
        if signal.getsignal(signal.SIGTERM) in (signal.SIG_DFL, None):
            signal.signal(signal.SIGTERM, _on_sigterm)
