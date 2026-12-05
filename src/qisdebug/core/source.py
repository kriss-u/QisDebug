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
from types import CodeType, FrameType, ModuleType

from .config import Config
from .ignores import scan
from .model import IgnoreComment, SourceLoc

MAX_CALLERS = 4


def file_digest(path: Path) -> str | None:
    """Hash a regular file without holding all its bytes in memory."""
    digest = hashlib.sha256()
    try:
        if not path.is_file():
            return None
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(64 * 1024), b""):
                digest.update(block)
    except OSError:
        return None
    return digest.hexdigest()


def _library_roots() -> tuple[str, ...]:
    """Return the directories whose files are never user code."""
    roots: set[str] = {str(Path(__file__).resolve().parent.parent)}
    paths = sysconfig.get_paths()
    for key in ("stdlib", "platstdlib", "purelib", "platlib"):
        if paths.get(key):
            roots.add(os.path.realpath(paths[key]))
    # Python built without user site-packages (as in Pyodide) gives None for
    # the user directory.
    for directory in [*site.getsitepackages(), site.getusersitepackages()]:
        if directory:
            roots.add(os.path.realpath(directory))
    return tuple(sorted(root.rstrip(os.sep) + os.sep for root in roots))


class SourceLocator:
    """Classifies frames as user or library code and turns them into :class:`SourceLoc`.

    The first location in a file reads it once, for its hash and its
    ``# qisdebug: ignore`` comments, which collect in :attr:`ignores`.
    """

    def __init__(self, config: Config, cwd: Path) -> None:
        self._include = config.include
        self._exclude = config.exclude
        self._cwd = str(cwd.resolve())
        self._roots = _library_roots()
        self._user: dict[str, bool] = {}
        self._hashes: dict[str, str | None] = {}
        self.ignores: list[IgnoreComment] = []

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
        file = self.display_path(code.co_filename)
        return SourceLoc(
            file=file,
            line=frame.f_lineno or 0,
            function=getattr(code, "co_qualname", code.co_name),
            sha256=self._read(code.co_filename, file),
        )

    def display_path(self, filename: str) -> str:
        """Return ``filename`` relative to the working directory when it lies inside it."""
        if filename.startswith("<"):
            return filename
        path = os.path.realpath(filename)
        if path.startswith(self._cwd + os.sep):
            return os.path.relpath(path, self._cwd)
        return path

    def fingerprints(self, script: str | None) -> dict[str, str]:
        """Return hashes of the script and imported or observed project files."""
        filenames = set(self._hashes)
        for module in tuple(sys.modules.values()):
            filename = vars(module).get("__file__") if isinstance(module, ModuleType) else None
            if isinstance(filename, str) and filename.endswith(".py"):
                path = os.path.realpath(filename)
                if path.startswith(self._cwd + os.sep) and self._classify(path):
                    filenames.add(path)
        if script:
            filenames.add(str(Path(self._cwd) / script))
        found = {}
        for filename in sorted(filenames):
            file = self.display_path(filename)
            digest = self._fingerprint(filename)
            if digest:
                found[file] = digest
        return found

    def _fingerprint(self, filename: str) -> str | None:
        """Read a digest without adding ignore directives from unobserved files."""
        if filename in self._hashes:
            return self._hashes[filename]
        if filename.startswith("<"):
            return None
        return file_digest(Path(filename))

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

    def _read(self, filename: str, file: str) -> str | None:
        """Return the file's sha256, reading its ignore comments the first time it is seen."""
        if filename in self._hashes:
            return self._hashes[filename]
        digest: str | None = None
        if not filename.startswith("<"):
            try:
                content = Path(filename).read_bytes()
            except OSError:
                content = None
            if content is not None:
                digest = hashlib.sha256(content).hexdigest()
                self.ignores.extend(scan(content, file))
        self._hashes[filename] = digest
        return digest


def caller_frame(depth: int = 1) -> FrameType | None:
    """Return the frame ``depth`` levels above the caller of this function."""
    # The documented fast frame accessor; inspect.stack() reads source for every frame.
    frame = sys._getframe(depth + 1)  # pylint: disable=protected-access
    return frame
