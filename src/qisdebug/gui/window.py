"""Create the pywebview window and hand it the bridge."""

from __future__ import annotations

import os
import sys
from importlib import import_module
from pathlib import Path

from .bridge import Bridge

ASSETS = Path(__file__).resolve().parent / "assets"
TITLE = "QisDebug"


def show(run_path: Path) -> None:
    """Open the window on ``run_path`` and block until it is closed."""
    if sys.platform == "darwin":
        foundation = import_module("Foundation")
        foundation.NSProcessInfo.processInfo().setProcessName_(TITLE)
        info = foundation.NSBundle.mainBundle().infoDictionary()
        info["CFBundleName"] = info["CFBundleDisplayName"] = TITLE
    # Bridge calls run on pywebview worker threads; matplotlib's default
    # backend on macOS refuses to start outside the main thread.
    os.environ.setdefault("MPLBACKEND", "Agg")
    import webview

    webview.create_window(
        TITLE,
        url=str(ASSETS / "index.html"),
        js_api=Bridge(run_path),
        width=1440,
        height=900,
        min_size=(960, 600),
        # pywebview turns text selection off by default; findings, source
        # and state must be selectable so selecting copies them.
        text_select=True,
    )
    webview.start(private_mode=True)
