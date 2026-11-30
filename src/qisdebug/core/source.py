"""Finding the user's line of code behind an SDK call.

A frame is *user code* unless its file lives in the standard library, in any
``site-packages`` directory, or in qisdebug itself. ``Config.include`` and
``Config.exclude`` globs override that. The decision depends only on the
file, so it is cached per filename. (Caching per code object would be
wrong: code objects compare equal across files when their bytecode and name
match, so a trivial user function could inherit a library function's
answer.)
"""

from __future__ import annotations

import fnmatch
import hashlib
import os
import site
import sys
import sysconfig
from collections.abc import Iterator
from pathlib import Path
from types import CodeType, FrameType

from .config import Config
from .model import SourceLoc

MAX_CALLERS = 4


def _library_roots() -> tuple[str, ...]:
    """Return the directories whose files are never user code."""
    roots: set[str] = {str(Path(__file__).resolve().parent.parent)}
    paths = sysconfig.get_paths()
    for key in ("stdlib", "platstdlib", "purelib", "platlib"):
        if paths.get(key):
            roots.add(os.path.realpath(paths[key]))
    # Either can be missing: Python built without user site-packages (as in
    # Pyodide) gives None for the user directory.
    getsite = getattr(site, "getsitepackages", None)
    directories = [*(getsite() if getsite else []), site.getusersitepackages()]
    for directory in directories:
        if directory:
            roots.add(os.path.realpath(directory))
    return tuple(sorted(root.rstrip(os.sep) + os.sep for root in roots))


class SourceLocator:
    """Classifies frames as user or library code and turns them into :class:`SourceLoc`."""

    def __init__(self, config: Config, cwd: Path) -> None:
        self._include = config.include
        self._exclude = config.exclude
        self._cwd = str(cwd.resolve())
        self._roots = _library_roots()
        self._user: dict[str, bool] = {}
        self._hashes: dict[str, str | None] = {}

    @property
    def cwd(self) -> str:
        """Return the resolved working directory paths are shown relative to."""
        return self._cwd

    def is_user_code(self, code: CodeType) -> bool:
        """Return whether ``code`` belongs to the user's program."""
        filename = code.co_filename
        cached = self._user.get(filename)
        if cached is not None:
            return cached
        result = self._classify(filename)
        self._user[filename] = result
        return result

    def _classify(self, filename: str) -> bool:
        if filename.startswith("<"):
            return not filename.startswith("<frozen")
        path = os.path.realpath(filename)
        candidates = (filename, path)
        if any(fnmatch.fnmatch(c, pattern) for c in candidates for pattern in self._include):
            return True
        if any(fnmatch.fnmatch(c, pattern) for c in candidates for pattern in self._exclude):
            return False
        return not path.startswith(self._roots)

    def location(self, frame: FrameType) -> SourceLoc:
        """Return the source location of ``frame``."""
        code = frame.f_code
        return SourceLoc(
            file=self.display_path(code.co_filename),
            line=frame.f_lineno or 0,
            function=getattr(code, "co_qualname", code.co_name),
            sha256=self._hash(code.co_filename),
        )

    def display_path(self, filename: str) -> str:
        """Return ``filename`` relative to the working directory when it lies inside it."""
        if filename.startswith("<"):
            return filename
        path = os.path.realpath(filename)
        if path.startswith(self._cwd + os.sep):
            return os.path.relpath(path, self._cwd)
        return path

    def user_frames(self, frame: FrameType | None) -> Iterator[FrameType]:
        """Yield the user frames from ``frame`` outward."""
        while frame is not None:
            if self.is_user_code(frame.f_code):
                yield frame
            frame = frame.f_back

    def call_site(self, frame: FrameType | None) -> tuple[SourceLoc, list[SourceLoc]] | None:
        """Return the first user frame at or above ``frame`` and up to four user callers."""
        frames = self.user_frames(frame)
        first = next(frames, None)
        if first is None:
            return None
        callers = []
        for caller in frames:
            callers.append(self.location(caller))
            if len(callers) == MAX_CALLERS:
                break
        return self.location(first), callers

    def _hash(self, filename: str) -> str | None:
        if filename in self._hashes:
            return self._hashes[filename]
        digest: str | None = None
        if not filename.startswith("<"):
            try:
                digest = hashlib.sha256(Path(filename).read_bytes()).hexdigest()
            except OSError:
                digest = None
        self._hashes[filename] = digest
        return digest


def caller_frame(depth: int = 1) -> FrameType | None:
    """Return the frame ``depth`` levels above the caller of this function."""
    # The documented fast frame accessor; inspect.stack() reads source for every frame.
    frame = sys._getframe(depth + 1)  # pylint: disable=protected-access
    return frame
