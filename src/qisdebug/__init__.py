"""QisDebug: a findings-first debugger for Qiskit (1.0, in development).

Record a run without changing your code, in one of three ways::

    QISDEBUG=1 python script.py
    qisdebug run script.py

or, in code, with flat calls that need no re-indenting::

    import qisdebug

    qisdebug.start()
    # ... your existing Qiskit code ...
    qisdebug.end()

When recording ends, the run is written to one ``.qdrun`` file under
``.qisdebug/runs/``. Importing this module patches nothing; only
:func:`start` (or the ``QISDEBUG`` variable) does.
"""

from __future__ import annotations

from pathlib import Path

from .core import runfile
from .core.config import Config
from .core.errors import ExtraMissingError, QisDebugError, RunNotFoundError, RunSchemaError
from .core.model import Finding, Run, Severity
from .core.session import Session, end, recording, start

__version__ = "0.2.0"


def load_run(path: str | Path) -> Run:
    """Read and validate the run file at ``path``."""
    return runfile.read(Path(path))


__all__ = [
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
    "end",
    "load_run",
    "recording",
    "start",
]
