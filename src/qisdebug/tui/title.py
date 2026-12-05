"""Expose the terminal application's name while it runs."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterator
from contextlib import contextmanager


def _tmux(*args: str) -> str | None:
    try:
        result = subprocess.run(
            ["tmux", *args], capture_output=True, text=True, timeout=2, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout.rstrip("\n") if result.returncode == 0 else None


@contextmanager
def _tmux_window(name: str) -> Iterator[None]:
    """Temporarily name an automatically named window, leaving custom names alone."""
    pane = os.environ.get("TMUX_PANE") if os.environ.get("TMUX") else None
    info = (
        _tmux("display-message", "-p", "-t", pane, "#{window_id} #{automatic-rename}")
        if pane else None
    )
    if info is None or not info.endswith(" 1"):
        yield
        return
    window = info.split()[0]
    local = _tmux("show-options", "-wqv", "-t", window, "automatic-rename")
    renamed = local is not None and _tmux("rename-window", "-t", window, name) is not None
    try:
        yield
    finally:
        if renamed and _tmux("display-message", "-p", "-t", window, "#{window_name}") == name:
            if local:
                _tmux("set-option", "-w", "-t", window, "automatic-rename", local)
            else:
                _tmux("set-option", "-wu", "-t", window, "automatic-rename")


@contextmanager
def terminal_title(name: str) -> Iterator[None]:
    """Push the current terminal or pane title, then restore it when the view closes."""
    if not sys.stdout.isatty() or os.environ.get("TERM") == "dumb":
        yield
        return
    sys.stdout.write(f"\033[22;2t\033]2;{name}\033\\")
    sys.stdout.flush()
    try:
        with _tmux_window(name):
            yield
    finally:
        sys.stdout.write("\033[23;2t")
        sys.stdout.flush()
