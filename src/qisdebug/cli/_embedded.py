"""Run a recording in the host interpreter when child processes are unavailable."""

from __future__ import annotations

import os
import sys
import traceback
from collections import deque
from contextlib import nullcontext, redirect_stdout

from .._runtime import interpreter_state, run_target
from ..core import session


class _ScriptOutput:
    """Send script output to stderr while retaining the requested stdout tail."""

    def __init__(self, tail: deque[str]) -> None:
        self.tail = tail
        self.stream = sys.stderr
        self.partial = ""

    def write(self, text: str) -> int:
        """Forward text and keep its complete lines for JSON output."""
        written = self.stream.write(text)
        *lines, self.partial = (self.partial + text).split("\n")
        self.tail.extend(line.removesuffix("\r") for line in lines)
        return written

    def flush(self) -> None:
        """Flush the underlying console stream."""
        self.stream.flush()

    def finish(self) -> None:
        """Record any final line that had no newline."""
        if self.partial:
            self.tail.append(self.partial)

    def __getattr__(self, attr: str) -> object:
        return getattr(self.stream, attr)


def _print_script_error(error: BaseException, path: str | None) -> None:
    report = traceback.TracebackException.from_exception(error)
    if path is not None:
        frames = list(report.stack)
        first = next((i for i, frame in enumerate(frames) if frame.filename == path), 0)
        report.stack = traceback.StackSummary.from_list(frames[first:])
    sys.stderr.write("".join(report.format()))


def run_script(argv: list[str], environment: dict[str, str], tail: deque[str] | None) -> int:
    """Run the recording target, close its session and return its process-style exit code."""
    output = _ScriptOutput(tail) if tail is not None else None
    redirect = redirect_stdout(output) if output is not None else nullcontext()
    code = 0
    error: BaseException | None = None
    path = os.path.abspath(argv[0]) if argv[0] != "-m" else None
    with interpreter_state(environment), redirect:
        session.start(origin=session.Origin(started_by="run"))
        try:
            run_target(argv)
        except SystemExit as exit_request:
            if isinstance(exit_request.code, int):
                code = exit_request.code % 256
            elif exit_request.code is not None:
                print(exit_request.code, file=sys.stderr)
                code = 1
        except KeyboardInterrupt:
            raise
        except BaseException as caught:
            error, code = caught, 1
            _print_script_error(caught, path)
        finally:
            if output is not None:
                output.finish()
            session.end(error=error)
    return code
