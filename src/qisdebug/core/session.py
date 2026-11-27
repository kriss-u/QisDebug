"""The one recording session a process can have.

:func:`start` loads the SDK adapter and installs its hooks; :func:`end`
removes them, builds the run, writes it to one ``.qdrun`` file and prints
where it went. A session that is never ended explicitly is ended by an exit
handler, and by a ``SIGTERM`` handler when the program has none of its own,
so a run killed by a timeout still leaves its file behind.

The user's process never analyses the run. Analysis is a separate step
(stage 2) started after the file is written.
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
from typing import Literal

from . import patches, runfile
from .adapter import DEFAULT_ADAPTER, Adapter, InstallReport, load_adapter
from .config import Config
from .model import Manifest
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


class Session:
    """A recording in progress: its configuration, recorder and adapter."""

    def __init__(
        self, config: Config, started_by: StartedBy, adapter: Adapter, adapter_module: str
    ) -> None:
        cwd = Path.cwd()
        run_dir = config.run_dir if config.run_dir.is_absolute() else cwd / config.run_dir
        self.config = config.model_copy(update={"run_dir": run_dir})
        self.started_by: StartedBy = started_by
        self.recorder = Recorder()
        self.locator = SourceLocator(self.config, cwd)
        self.adapter = adapter
        self.adapter_module = adapter_module
        self.report = InstallReport()

    def install(self) -> None:
        """Install the adapter's hooks and record which layers attached."""
        self.report = self.adapter.install(self.recorder, self.locator, self.config)
        self.recorder.set_hooks(self.report.hooks, self.report.missing)

    def finish(self) -> Path:
        """Remove the hooks, write the run file and return its path."""
        try:
            self.adapter.uninstall()
        finally:
            for name in patches.restore_all():
                self.recorder.hook_error("restore", RuntimeError(f"could not restore {name}"))
        redactor = Redactor(self.config.redact_patterns)
        run = self.recorder.build_run(self._manifest(redactor))
        return runfile.write(run, self._run_path(), redactor)

    def _manifest(self, redactor: Redactor) -> Manifest:
        script = sys.argv[0] if sys.argv and sys.argv[0] not in ("", "-c") else None
        return Manifest(
            qisdebug=_package_version(),
            python=sys.version.split()[0],
            sdk=self.adapter.name,
            adapter=self.adapter_module,
            sdk_version=self.adapter.sdk_version(),
            extras=self.adapter.extras(),
            script=self.locator.display_path(script) if script else None,
            argv=redactor.scrub_argv(list(sys.argv[1:])),
            cwd=self.locator.cwd,
            started=self.recorder.started,
            ended=time.time(),
            started_by=self.started_by,
        )

    def _run_path(self) -> Path:
        stamp = time.strftime("%Y-%m-%dT%H-%M-%S", time.localtime(self.recorder.started))
        millis = int((self.recorder.started % 1) * 1000)
        stem = Path(sys.argv[0]).stem if sys.argv and sys.argv[0] not in ("", "-c") else "session"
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
    started_by: StartedBy = "start",
    adapter: str = DEFAULT_ADAPTER,
) -> Session:
    """Start recording, or return the session that is already recording."""
    with _lock:
        if _STATE.active is not None:
            return _STATE.active
        resolved = Config.from_env(config)
        if run_dir is not None:
            resolved = resolved.model_copy(update={"run_dir": Path(run_dir)})
        session = Session(resolved, started_by, load_adapter(adapter), adapter)
        session.install()
        _STATE.active = session
        _install_exit_handlers()
        return session


def end() -> Path | None:
    """Stop recording and write the run file; return its path, or None if not recording."""
    with _lock:
        session, _STATE.active = _STATE.active, None
    if session is None:
        return None
    path = session.finish()
    mode = os.environ.get(ANALYZE_VARIABLE, "background")
    if mode == "background":
        from .analyzer import spawn_detached

        spawn_detached(path)
        print(
            f"qisdebug: recorded -> {path}; analysing in background (qisdebug show)",
            file=sys.stderr,
        )
    else:
        print(f"qisdebug: recorded -> {path}", file=sys.stderr)
    report = os.environ.get(REPORT_VARIABLE)
    if report:
        Path(report).write_text(str(path), encoding="utf-8")
    return path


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
    if _STATE.active is not None:
        end()


def _on_sigterm(signum: int, _frame: FrameType | None) -> None:
    if _STATE.active is not None:
        end()
    signal.signal(signum, signal.SIG_DFL)
    os.kill(os.getpid(), signum)


def _install_exit_handlers() -> None:
    if _STATE.handlers_installed:
        return
    _STATE.handlers_installed = True
    atexit.register(_at_exit)
    if threading.current_thread() is threading.main_thread() and hasattr(signal, "SIGTERM"):
        if signal.getsignal(signal.SIGTERM) in (signal.SIG_DFL, None):
            signal.signal(signal.SIGTERM, _on_sigterm)
