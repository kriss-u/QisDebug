"""The window's ``js_api``: one method per ``core.query`` call, returning JSON-ready dicts.

The page holds every piece of view state (the cursor, the selected finding,
collapsed groups). The bridge only remembers which run file the window is
showing, so a reload or a second window reads the same thing. Errors a
reader can cause (an unknown finding, a point that does not resolve) come
back as ``{"error": message}`` instead of a rejected promise.

``rerun`` runs the recorded script again with ``qisdebug run`` in a child
process, in the directory it first ran in, and switches the window to the
new run file.
"""

from __future__ import annotations

import base64
import functools
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

from ..core import query
from ..core.errors import QisDebugError
from ..core.model import Run
from ..core.runfile import SUFFIX
from . import highlight, images

Payload = dict[str, Any]
Runner = Callable[[list[str], Path], int]


def _run_child(command: list[str], cwd: Path) -> int:
    """Run ``command`` in ``cwd`` with its output discarded and return its exit code."""
    completed = subprocess.run(command, cwd=cwd, capture_output=True, check=False)
    return completed.returncode


def _reported(method: Callable[..., Payload]) -> Callable[..., Payload]:
    """Return ``method`` with qisdebug errors turned into an ``error`` payload."""

    @functools.wraps(method)
    def wrapper(*args: Any, **kwargs: Any) -> Payload:
        try:
            return method(*args, **kwargs)
        except QisDebugError as error:
            return {"error": str(error)}

    return wrapper


class Bridge:
    """The object pywebview exposes to the page as ``window.pywebview.api``."""

    def __init__(self, run_path: Path, runner: Runner = _run_child) -> None:
        self._path = run_path
        self._runner = runner

    def _run(self) -> Run:
        return query.load(self._path)[1]

    @_reported
    def overview(self) -> Payload:
        """Return the run's manifest, verdict, findings, coverage, circuits and source files."""
        run = self._run()
        problems = sum(f.severity == "problem" for f in run.findings)
        executed = {item.program for e in run.executions for item in e.items}
        lengths: dict[str, int] = {}
        files: list[str] = []
        for op in run.ops:
            lengths[op.program] = lengths.get(op.program, 0) + 1
            if op.at is not None and op.at.file not in files:
                files.append(op.at.file)
        reason = _rerun_refusal(run)
        return {
            "run_id": query.run_id(self._path),
            "path": str(self._path),
            "script": run.manifest.script,
            "started": run.manifest.started,
            "started_by": run.manifest.started_by,
            "analysis": run.manifest.analysis.model_dump(mode="json"),
            "problems": problems,
            "warnings": len(run.findings) - problems,
            "findings": [f.model_dump(mode="json") for f in query.findings(run)],
            "coverage": query.coverage(run).model_dump(mode="json"),
            "programs": [
                {
                    "id": p.id,
                    "name": p.name,
                    "num_qubits": p.num_qubits,
                    "num_clbits": p.num_clbits,
                    "ops": lengths.get(p.id, 0),
                    "executed": p.id in executed,
                }
                for p in run.programs
            ],
            "files": files,
            "can_rerun": reason is None,
            "rerun_refused": reason,
        }

    @_reported
    def finding(self, finding_id: str) -> Payload:
        """Return one finding with its source excerpt, circuit excerpt and state."""
        return query.finding_detail(self._run(), finding_id).model_dump(mode="json")

    @_reported
    def program(self, program_id: str) -> Payload:
        """Return a circuit's ops, layers and function groups."""
        return query.program(self._run(), program_id).model_dump(mode="json")

    @_reported
    def state(self, program_id: str, upto: int, top_k: int = query.DEFAULT_TOP_K) -> Payload:
        """Return the state after the first ``upto`` instructions of a circuit."""
        return query.state(self._run(), program_id, int(upto), int(top_k)).model_dump(mode="json")

    @_reported
    def source(self, file: str) -> Payload:
        """Return a recorded source file, scrubbed, with highlighted HTML for each line."""
        excerpt = query.source_file(self._run(), file)
        payload = excerpt.model_dump(mode="json")
        payload["html"] = highlight.highlight([line.text for line in excerpt.lines])
        return payload

    @_reported
    def ops_at(self, at: str) -> Payload:
        """Return what ``file:line[#k]`` or ``circuit:op`` added, and the state after it."""
        return query.ops_at(self._run(), at).model_dump(mode="json")

    @_reported
    def transpile(self, program_id: str) -> Payload:
        """Return the transpiles that read or produced a circuit."""
        found = query.transpile(self._run(), program_id)
        return {"transpiles": [t.model_dump(mode="json") for t in found]}

    @_reported
    def drawing(self, program_id: str, upto: int, dark: bool = False) -> Payload:
        """Return the SDK's drawing of a circuit prefix as base64 PNG."""
        return query.drawing(self._run(), program_id, int(upto), bool(dark)).model_dump(mode="json")

    @_reported
    def bloch(self, program_id: str, upto: int, dark: bool = False) -> Payload:
        """Return one Bloch sphere per qubit after a circuit prefix, as base64 PNG."""
        view = query.state(self._run(), program_id, int(upto))
        missing = images.matplotlib_missing()
        if view.skipped or missing:
            return {"skipped": view.skipped or missing}
        png = images.bloch(view.bloch, bool(dark))
        return {"png_b64": base64.b64encode(png).decode("ascii")}

    @_reported
    def runs(self) -> Payload:
        """Return the runs in this run's directory, newest first."""
        found = query.runs(self._path.parent)
        return {"runs": [r.model_dump(mode="json") for r in found], "current": str(self._path)}

    @_reported
    def watch_runs(self) -> Payload:
        """Return runs of the same script recorded after the one the window shows."""
        run = self._run()
        newer = [
            r
            for r in query.runs(self._path.parent)
            if r.started > run.manifest.started
            and (r.script, r.cwd) == (run.manifest.script, run.manifest.cwd)
        ]
        return {"newer": [r.model_dump(mode="json") for r in newer]}

    @_reported
    def open_run(self, ref: str) -> Payload:
        """Switch the window to another run in the same directory and return its overview."""
        self._path = query.resolve_run(ref, self._path.parent)
        return self.overview()

    @_reported
    def compare(self, other: str) -> Payload:
        """Compare this run (as ``a``) with another run in the same directory (as ``b``)."""
        other_path, other_run = query.load(other, self._path.parent)
        diff = query.compare(
            self._run(), other_run, query.run_id(self._path), query.run_id(other_path)
        )
        return diff.model_dump(mode="json")

    @_reported
    def rerun(self) -> Payload:
        """Run the recorded script again and switch the window to the new run."""
        run = self._run()
        reason = _rerun_refusal(run)
        if reason is not None or run.manifest.script is None:
            raise QisDebugError(reason or "the run has no script")
        directory = self._path.parent
        before = {path.name for path in directory.glob(f"*{SUFFIX}")}
        command = [
            sys.executable,
            "-m",
            "qisdebug",
            "run",
            "--dir",
            str(directory),
            run.manifest.script,
            *run.manifest.argv,
        ]
        code = self._runner(command, Path(run.manifest.cwd))
        new = [p for p in directory.glob(f"*{SUFFIX}") if p.name not in before]
        if not new:
            raise QisDebugError(f"the rerun exited {code} without writing a run file")
        self._path = max(new, key=lambda p: p.stat().st_mtime)
        return self.overview() | {"exit_code": code}


def _rerun_refusal(run: Run) -> str | None:
    """Return why ``run`` cannot be run again from the window, or None if it can."""
    if run.manifest.script is None:
        return "the run was not recorded from a script"
    if any("[REDACTED" in arg for arg in run.manifest.argv):
        return "the script's arguments held a secret, which the run file does not keep"
    if not (Path(run.manifest.cwd) / run.manifest.script).exists():
        return f"{run.manifest.script} is not in {run.manifest.cwd} any more"
    return None
