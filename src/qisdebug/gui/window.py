"""Create the pywebview window and hand it the bridge."""

from __future__ import annotations

import os
from pathlib import Path

from ..core import query
from .bridge import Bridge

ASSETS = Path(__file__).resolve().parent / "assets"


def show(run_path: Path) -> None:
    """Open the window on ``run_path`` and block until it is closed."""
    # Bridge calls run on pywebview worker threads; matplotlib's default
    # backend on macOS refuses to start outside the main thread.
    os.environ.setdefault("MPLBACKEND", "Agg")
    import webview

    webview.create_window(
        f"qisdebug: {query.run_id(run_path)}",
        url=str(ASSETS / "index.html"),
        js_api=Bridge(run_path),
        width=1440,
        height=900,
        min_size=(960, 600),
    )
    webview.start(private_mode=True)
