"""QisDebug: a findings-first debugger for Qiskit (1.0, in development).

Record a run without changing your code, in one of three ways::

    QISDEBUG=1 python script.py
    qisdebug run script.py

or, in code, with flat calls that need no re-indenting::

    import qisdebug

    qisdebug.start()
    # ... your existing Qiskit code ...
    qisdebug.assert_state(qc, expected)   # optional; free when not recording
    qisdebug.end()

``qisdebug.start(view="tui")`` (or ``"gui"``) also opens the run in the
terminal view (or the window) when the script ends, so plain
``python script.py`` is enough. When recording ends, the run is written to
one ``.qdrun`` file under ``.qisdebug/runs/``. Importing this module patches nothing; only
:func:`start` (or the ``QISDEBUG`` variable) does.
"""

from __future__ import annotations

from importlib import metadata as _metadata
from pathlib import Path

from .core import runfile
from .core.assertions import assert_distribution, assert_equivalent, assert_state
from .core.config import Config
from .core.errors import (
    AssertionFailedError,
    ExtraMissingError,
    QisDebugError,
    RunNotFoundError,
    RunSchemaError,
)
from .core.model import Finding, Run, Severity
from .core.session import Session, end, recording, start

# The installed metadata is the one version string (PEP 440, as pip shows it).
try:
    __version__ = _metadata.version("qisdebug")
except _metadata.PackageNotFoundError:
    __version__ = "0+unknown"


def load_run(path: str | Path) -> Run:
    """Read and validate the run file at ``path``."""
    return runfile.read(Path(path))


__all__ = [
    "AssertionFailedError",
    "Config",
    "ExtraMissingError",
    "Finding",
    "QisDebugError",
    "Run",
    "RunNotFoundError",
    "RunSchemaError",
    "Session",
    "Severity",
    "__version__",
    "assert_distribution",
    "assert_equivalent",
    "assert_state",
    "end",
    "load_run",
    "recording",
    "start",
]
