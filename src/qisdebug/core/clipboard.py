"""Put text on the system clipboard with the platform's own tool.

The window and the terminal view copy findings with it. Textual's own copy
writes an OSC 52 escape, which macOS Terminal ignores, and a web view's
clipboard API needs a user gesture that an async bridge call has lost, so
both surfaces hand the text to the operating system instead. Nothing here
is used over SSH: a tool run there would fill the remote machine's
clipboard, not the user's.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys


def _commands() -> list[tuple[list[str], str]]:
    """Return the commands to try, each with the encoding it reads text in."""
    if sys.platform == "darwin":
        return [(["pbcopy"], "utf-8")]
    if sys.platform == "win32":
        # clip.exe reads the console code page unless the text starts with a
        # UTF-16 byte order mark, so kets and source lines survive this way.
        return [(["clip"], "utf-16")]
    commands: list[tuple[list[str], str]] = []
    if os.environ.get("WAYLAND_DISPLAY"):
        commands.append((["wl-copy"], "utf-8"))
    if os.environ.get("DISPLAY"):
        commands.append((["xclip", "-selection", "clipboard"], "utf-8"))
        commands.append((["xsel", "--clipboard", "--input"], "utf-8"))
    return commands


def remote() -> bool:
    """Return whether this process runs in an SSH session."""
    return bool(os.environ.get("SSH_CONNECTION") or os.environ.get("SSH_TTY"))


def copy(text: str) -> bool:
    """Put ``text`` on the system clipboard; return whether a tool took it."""
    for command, encoding in _commands():
        if shutil.which(command[0]) is None:
            continue
        try:
            done = subprocess.run(
                command, input=text.encode(encoding), capture_output=True, timeout=5, check=False
            )
        except (OSError, subprocess.SubprocessError):
            continue
        if done.returncode == 0:
            return True
    return False
