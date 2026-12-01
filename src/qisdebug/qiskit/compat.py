"""Resolving Qiskit internals without failing when they move.

Every patch target is looked up through :func:`resolve`, which returns None
instead of raising, so a missing internal becomes an entry in the run's
coverage rather than an ImportError in the user's program.
"""

from __future__ import annotations

import importlib
import sys
import threading
from collections.abc import Callable, Sequence
from importlib import metadata
from importlib.abc import MetaPathFinder
from importlib.machinery import ModuleSpec
from types import ModuleType
from typing import Any


def resolve(module_path: str, attribute: str) -> Any | None:
    """Return ``module_path.attribute``, or None if either is missing."""
    try:
        module = importlib.import_module(module_path)
    except ImportError:
        return None
    return getattr(module, attribute, None)


class _AfterImport(MetaPathFinder):
    """A ``sys.meta_path`` finder that calls back once a module finishes loading.

    It finds nothing itself: it asks the finders after it for the spec, then
    wraps that spec's loader's ``exec_module``. The loader object stays the
    one the module would have had, so ``module.__loader__`` and resource
    lookups through it are unchanged.
    """

    def __init__(self, name: str, callback: Callable[[ModuleType], None]) -> None:
        """Watch for ``name`` and call ``callback`` with the module once it has loaded."""
        self.name = name
        self.callback = callback
        self._lock = threading.Lock()
        self._fired = False

    def find_spec(
        self, fullname: str, path: Sequence[str] | None, target: ModuleType | None = None
    ) -> ModuleSpec | None:
        """Return the spec the other finders give ``fullname``, with its loader wrapped."""
        if fullname != self.name:
            return None
        with self._lock:
            if self._fired:
                return None
            self._fired = True
        self.cancel()
        spec = None
        for finder in sys.meta_path:
            find = getattr(finder, "find_spec", None)
            if find is not None and (spec := find(fullname, path, target)) is not None:
                break
        loader = None if spec is None else spec.loader
        if loader is None or not hasattr(loader, "exec_module"):
            return spec
        original = loader.exec_module
        callback = self.callback

        def exec_module(module: ModuleType) -> None:
            original(module)
            try:
                callback(module)
            except Exception:  # installing hooks must never fail the user's import
                pass

        setattr(loader, "exec_module", exec_module)
        return spec

    def cancel(self) -> None:
        """Stop watching, if still watching."""
        try:
            sys.meta_path.remove(self)
        except ValueError:
            pass


def when_imported(name: str, callback: Callable[[ModuleType], None]) -> Callable[[], None]:
    """Call ``callback(module)`` once top-level module ``name`` is first imported.

    Returns a function that stops watching. A module already in
    ``sys.modules`` is not imported again, so the caller handles that case.
    """
    watcher = _AfterImport(name, callback)
    sys.meta_path.insert(0, watcher)
    return watcher.cancel


def distribution_version(name: str) -> str | None:
    """Return the installed version of distribution ``name``, or None."""
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None
