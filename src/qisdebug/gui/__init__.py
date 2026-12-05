"""The desktop window: three panes over one cursor, reading a run through ``core.query``.

``qisdebug show --gui`` starts ``python -m qisdebug.gui RUN`` so the CLI never
imports this package. The window is pywebview over the operating system's
own web view, showing the page in ``assets/`` from pywebview's local server;
nothing is written as an HTML file.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

from ..core.errors import ExtraMissingError

FEATURE = "the qisdebug window"


def available() -> bool:
    """Return whether pywebview, which the window needs, is installed."""
    return "webview" in sys.modules or importlib.util.find_spec("webview") is not None


def open_window(run_path: str | Path) -> None:
    """Open the window on ``run_path`` and return when it is closed."""
    if not available():
        raise ExtraMissingError("gui", FEATURE)
    from .window import show

    show(Path(run_path))
