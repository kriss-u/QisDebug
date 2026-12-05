"""Starting a session from the ``QISDEBUG`` environment variable.

``qisdebug.pth``, installed at the root of ``site-packages``, imports this
module at interpreter start only when ``QISDEBUG`` is set. Importing it
starts a session unless this process is a child of one that is already
recording (``QISDEBUG_PID`` names a different process), or ``QISDEBUG`` is
``probe``, which ``qisdebug run`` uses to check that the hook fires.

Run as ``python -m qisdebug._startup script.py [args]`` (or
``-m module [args]``), it starts the session itself and then runs the
target, for interpreters where the ``.pth`` hook does not fire.
"""

from __future__ import annotations

import os
import runpy
import sys
from types import TracebackType

PID_VARIABLE = "QISDEBUG_PID"
PROBE_MARKER = "qisdebug-startup-hook-ok"


def _start_from_environment() -> None:
    value = os.environ.get("QISDEBUG", "")
    if not value or value == "0":
        return
    if value == "probe":
        print(PROBE_MARKER, file=sys.stderr)
        return
    owner = os.environ.get(PID_VARIABLE)
    if owner and owner != str(os.getpid()):
        return
    os.environ[PID_VARIABLE] = str(os.getpid())
    from .core import session

    started_by = "run" if os.environ.get("QISDEBUG_ANALYZE") == "parent" else "env"
    if started_by == "run":
        _quiet_interrupt()
    session.start(origin=session.Origin(started_by=started_by))
    current = session.active()
    if current is not None:
        print(
            f"qisdebug: recording (QISDEBUG={value}) -> {current.config.run_dir}", file=sys.stderr
        )


def _quiet_interrupt() -> None:
    # The parent CLI reports interruptions. Keep the user's other tracebacks as usual.
    previous = sys.excepthook

    def report(
        kind: type[BaseException], error: BaseException, trace: TracebackType | None
    ) -> None:
        if not isinstance(error, KeyboardInterrupt):
            previous(kind, error, trace)

    sys.excepthook = report


def _main(argv: list[str]) -> None:
    """Start a session, then run ``script.py [args]`` or ``-m module [args]`` as ``__main__``."""
    if not argv:
        raise SystemExit("usage: python -m qisdebug._startup (script.py | -m module) [args]")
    os.environ.setdefault("QISDEBUG", "1")
    _start_from_environment()
    if argv[0] == "-m":
        if len(argv) < 2:
            raise SystemExit("usage: python -m qisdebug._startup -m module [args]")
        sys.argv = argv[1:]
        runpy.run_module(argv[1], run_name="__main__", alter_sys=True)
    else:
        sys.argv = list(argv)
        sys.path.insert(0, os.path.dirname(os.path.abspath(argv[0])))
        runpy.run_path(argv[0], run_name="__main__")


if __name__ == "__main__":
    _main(sys.argv[1:])
else:
    _start_from_environment()
