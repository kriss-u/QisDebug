"""Capabilities and script entry points shared by native and embedded runtimes."""

from __future__ import annotations

import os
import runpy
import sys
from collections.abc import Iterator, Mapping
from contextlib import contextmanager


def is_wasm() -> bool:
    """Whether Python is running in a WebAssembly runtime without child processes."""
    return sys.platform in ("emscripten", "wasi")


@contextmanager
def interpreter_state(
    environment: Mapping[str, str] | None = None, cwd: os.PathLike[str] | None = None,
) -> Iterator[None]:
    """Restore the host interpreter's process settings after an embedded command."""
    variables, directory = dict(os.environ), os.getcwd()
    argv, paths, hook = sys.argv, sys.path, sys.excepthook
    args, entries = list(argv), list(paths)
    streams = sys.stdin, sys.stdout, sys.stderr
    try:
        if environment is not None:
            os.environ.clear()
            os.environ.update(environment)
        if cwd is not None:
            os.chdir(cwd)
        yield
    finally:
        sys.stdin, sys.stdout, sys.stderr = streams
        sys.argv, sys.path, sys.excepthook = argv, paths, hook
        argv[:], paths[:] = args, entries
        os.environ.clear()
        os.environ.update(variables)
        os.chdir(directory)


def run_target(argv: list[str]) -> None:
    """Execute a script or module as ``__main__`` with Python's usual arguments."""
    if argv[0] == "-m":
        if len(argv) < 2:
            raise SystemExit("usage: python -m qisdebug._startup -m module [args]")
        sys.argv = argv[1:]
        runpy.run_module(argv[1], run_name="__main__", alter_sys=True)
    else:
        sys.argv = list(argv)
        sys.path.insert(0, os.path.dirname(os.path.abspath(argv[0])))
        runpy.run_path(argv[0], run_name="__main__")
