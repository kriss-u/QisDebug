"""Put text, or a PNG image, on the system clipboard with the platform's own tool.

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
import tempfile

from .._runtime import is_wasm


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
    if is_wasm():
        return False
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


def _image_commands(path: str) -> list[list[str]]:
    """Return the commands to try that put the PNG at ``path`` on the clipboard as an image."""
    if sys.platform == "darwin":
        script = f'set the clipboard to (read (POSIX file "{path}") as «class PNGf»)'
        return [["osascript", "-e", script]]
    if sys.platform == "win32":
        script = (
            "Add-Type -AssemblyName System.Windows.Forms, System.Drawing; "
            f"$image = [System.Drawing.Image]::FromFile('{path}'); "
            "[System.Windows.Forms.Clipboard]::SetImage($image); $image.Dispose()"
        )
        return [["powershell", "-NoProfile", "-STA", "-Command", script]]
    commands: list[list[str]] = []
    if os.environ.get("WAYLAND_DISPLAY"):
        commands.append(["wl-copy", "--type", "image/png"])
    if os.environ.get("DISPLAY"):
        commands.append(["xclip", "-selection", "clipboard", "-t", "image/png", "-i", path])
    return commands


def copy_image(png: bytes) -> bool:
    """Put a PNG on the system clipboard as an image; return whether a tool took it.

    The image goes through a temporary file, which macOS and Windows read
    by path; ``wl-copy`` reads it from standard input instead.
    """
    if is_wasm():
        return False
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "circuit.png")
        with open(path, "wb") as file:
            file.write(png)
        for command in _image_commands(path):
            if shutil.which(command[0]) is None:
                continue
            given = png if command[0] == "wl-copy" else None
            try:
                done = subprocess.run(
                    command, input=given, capture_output=True, timeout=10, check=False
                )
            except (OSError, subprocess.SubprocessError):
                continue
            if done.returncode == 0:
                return True
    return False
