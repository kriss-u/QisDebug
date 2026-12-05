"""The terminal view: the window's three panes and cursor, for terminals without a display.

``qisdebug show --tui`` starts ``python -m qisdebug.tui RUN`` so the CLI never
imports this package. It needs Textual (the ``tui`` extra) and reads the run
only through ``core.query`` and ``core.viewer``, like the window.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

from ..core.errors import ExtraMissingError

FEATURE = "the qisdebug terminal view"


def available() -> bool:
    """Return whether Textual, which the terminal view needs, is installed."""
    return importlib.util.find_spec("textual") is not None


def open_tui(run_path: str | Path) -> None:
    """Show the terminal view of ``run_path`` and return when it is closed."""
    if not available():
        raise ExtraMissingError("tui", FEATURE)
    from .app import QisDebugApp
    from .title import terminal_title

    app = QisDebugApp(Path(run_path))
    with terminal_title(app.title):
        app.run()
