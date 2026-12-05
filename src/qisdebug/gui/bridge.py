"""The window's ``js_api``: run queries and viewer preferences as JSON-ready dicts.

The page holds every piece of view state (the cursor, the selected finding,
collapsed groups). The bridge reads the current run and the project's color
preference. Errors such as an unknown finding or an unresolved point come
back as ``{"error": message}`` instead of a rejected promise.

``overview`` returns at once, even while the run is still being analysed,
so the window can open with "analysing"; ``analyse`` waits for the analysis
and returns the finished overview. ``rerun`` runs the recorded script again
(see ``core.viewer``) and switches the window to the new run file.
"""

from __future__ import annotations

import base64
import functools
import os
from collections.abc import Callable
from contextlib import AbstractContextManager, nullcontext
from pathlib import Path
from threading import Lock
from typing import Any

from .._appearance import ColorMode, color_mode_path, load_color_mode, save_color_mode
from .._runtime import interpreter_state, is_wasm
from ..core import clipboard, comparison, drawings, query, runfile, viewer
from ..core.errors import QisDebugError
from ..core.model import Run
from . import highlight, images

Payload = dict[str, Any]
# Wide enough that a copied drawing is never cut to its right end.
COPY_WIDTH = 100_000


def _overview_payload(overview: viewer.Overview, run: Run) -> Payload:
    """Include recorded quantum registers for labeling findings and state."""
    payload = overview.model_dump(mode="json")
    payload["qubit_registers"] = {
        program.id: [register.model_dump(mode="json") for register in program.qregs]
        for program in run.programs
        if program.qregs
    }
    return payload


def _reported(method: Callable[..., Payload]) -> Callable[..., Payload]:
    """Return ``method`` with qisdebug errors turned into an ``error`` payload."""

    @functools.wraps(method)
    def wrapper(*args: Any, **kwargs: Any) -> Payload:
        try:
            return method(*args, **kwargs)
        except QisDebugError as error:
            return {"error": str(error)}

    return wrapper


class Bridge:  # pylint: disable=too-many-public-methods,too-many-instance-attributes
    """The object pywebview exposes to the page as ``window.pywebview.api``."""

    def __init__(self, run_path: Path, runner: viewer.Runner = viewer.run_child) -> None:
        self._path = run_path
        self._color_mode_path = color_mode_path(run_path)
        self._color_mode_lock = Lock()
        self._color_mode_revision = 0
        self._baseline = os.environ.get("QISDEBUG_BASELINE") or None
        self._runner = runner
        self._latest = viewer.Latest()
        self._compared: comparison.Comparison | None = None
        self._comparison_revision = 0
        self._comparison_lock = Lock()

    def _run(self) -> Run:
        with self._baseline_scope():
            return query.load(self._path)[1]

    def _baseline_scope(self) -> AbstractContextManager[None]:
        """Remember the baseline after the browser host restores its environment."""
        if not is_wasm():
            return nullcontext()
        environment = dict(os.environ)
        if self._baseline is None:
            environment.pop("QISDEBUG_BASELINE", None)
        else:
            environment["QISDEBUG_BASELINE"] = self._baseline
        return interpreter_state(environment)

    def color_mode(self, mode: str | None = None, revision: int = 0) -> Payload:
        """Read or save the viewer color preference."""
        if mode is None:
            with self._color_mode_lock:
                return {
                    "mode": load_color_mode(self._color_mode_path).value,
                    "revision": self._color_mode_revision,
                }
        try:
            selected = ColorMode(mode)
        except ValueError:
            return {"error": "Choose System, Light, or Dark."}
        # pywebview dispatches calls on worker threads. Honor the latest selection
        # even if two calls reach Python out of order.
        with self._color_mode_lock:
            if revision >= self._color_mode_revision:
                self._color_mode_revision = revision
                try:
                    save_color_mode(self._color_mode_path, selected)
                except OSError:
                    return {"error": "Could not save the color mode."}
        return {"mode": mode}

    @_reported
    def overview(self) -> Payload:
        """Return the run's manifest, verdict, findings, coverage, circuits and source files."""
        with self._baseline_scope():
            path = self._path
            run = runfile.read(path)
            return _overview_payload(viewer.summarize(path, run), run)

    @_reported
    def analyse(self) -> Payload:
        """Wait for the run's analysis (doing it here if no one else is); return the overview."""
        with self._baseline_scope():
            path, run = query.load(self._path)
            return _overview_payload(viewer.summarize(path, run), run)

    @_reported
    def finding(self, finding_id: str) -> Payload:
        """Return one finding with its source excerpt, circuit excerpt and state."""
        return query.finding_detail(self._run(), finding_id).model_dump(mode="json")

    @_reported
    def copy(self, pane: str, ref: str = "", upto: int = 0) -> Payload:
        """Put a pane's text on the clipboard; ``copied`` is false when no tool took it.

        ``pane`` is ``finding`` (``ref`` its id), ``state`` or ``circuit``
        (``ref`` the circuit, up to ``upto`` instructions), or ``selection``
        (``ref`` the text selected in the window). The circuit is copied as
        a picture (``image``, base64 PNG) when one can be drawn, and as
        Qiskit's text drawing when not (``as_text`` says why).
        """
        if pane == "finding":
            text = query.finding_text(query.finding_by_id(self._run(), ref))
        elif pane == "state":
            text = query.state_text(query.state(self._run(), ref, int(upto), query.DEFAULT_TOP_K))
        elif pane == "circuit":
            picture = drawings.picture(self._run(), ref, int(upto))
            if picture.png_b64 is not None:
                png = base64.b64decode(picture.png_b64)
                return {
                    "copied": clipboard.copy_image(png),
                    "image": picture.png_b64,
                    "first_op": picture.first_op,
                }
            drawn = drawings.drawing_text(self._run(), ref, int(upto), width=COPY_WIDTH)
            if drawn.text is None:
                return {"error": f"The circuit cannot be copied: {drawn.skipped}"}
            return {
                "copied": clipboard.copy(drawn.text),
                "text": drawn.text,
                "as_text": picture.skipped,
            }
        elif pane == "selection":
            text = ref
        else:
            return {"error": f"Nothing to copy called {pane!r}"}
        return {"copied": clipboard.copy(text), "text": text}

    @_reported
    def program(self, program_id: str) -> Payload:
        """Return a circuit's ops, layers and function groups."""
        return query.program(self._run(), program_id).model_dump(mode="json")

    @_reported
    def state(self, program_id: str, upto: int, top_k: int = query.DEFAULT_TOP_K) -> Payload:
        """Return the state after the first ``upto`` instructions of a circuit."""
        wanted = self._latest.want(program_id, int(upto))
        view = query.state(self._run(), program_id, int(upto), int(top_k), wanted)
        return view.model_dump(mode="json")

    @_reported
    def comparison(self, finding_id: str, revision: int = 0) -> Payload:
        """Return the two circuits an E2 or P5 finding compares, side by side."""
        found = comparison.comparison(self._path, self._run(), finding_id)
        return self._set_comparison(found, revision)

    @_reported
    def compare_circuits(self, left: str, right: str, revision: int = 0) -> Payload:
        """Open the comparison of two circuits in the current run."""
        found = comparison.circuits(self._path, self._run(), left, right)
        return self._set_comparison(found, revision)

    def _set_comparison(self, found: comparison.Comparison, revision: int) -> Payload:
        with self._comparison_lock:
            if revision >= self._comparison_revision:
                self._comparison_revision = revision
                self._compared = found
        return found.model_dump(mode="json")

    @_reported
    def compared_state(self, before: int, after: int, revision: int = 0) -> Payload:
        """Return the states at the cursors of the open comparison, and their fidelity."""
        with self._comparison_lock:
            compared = self._compared
            if compared is None or self._comparison_revision != revision:
                raise QisDebugError("no comparison is open at this revision")
        wanted = self._latest.want(f"compare:{revision}:{int(before)}", int(after))
        pair = comparison.pair_state(compared, (int(before), int(after)), still_wanted=wanted)
        return pair.model_dump(mode="json")

    @_reported
    def source(self, file: str) -> Payload:
        """Return highlighted source and the kinds of instructions recorded at each line."""
        run = self._run()
        excerpt = query.source_file(run, file)
        lines = {line.number for line in excerpt.lines if line.marked}
        payload = excerpt.model_dump(mode="json")
        payload["html"] = highlight.highlight([line.text for line in excerpt.lines])
        payload["instruction_kinds"] = viewer.source_instruction_kinds(run, file, lines)
        return payload

    @_reported
    def ops_at(self, at: str) -> Payload:
        """Return what ``file:line[#k]``, ``file:function[#k]`` or ``circuit:op`` added."""
        return query.ops_at(self._run(), at).model_dump(mode="json")

    @_reported
    def transpile(self, program_id: str) -> Payload:
        """Return the transpiles that read or produced a circuit."""
        found = query.transpile(self._run(), program_id)
        return {"transpiles": [t.model_dump(mode="json") for t in found]}

    @_reported
    def drawing(self, program_id: str, upto: int, dark: bool = False) -> Payload:
        """Return the SDK's drawing of a circuit prefix as base64 PNG."""
        drawn = drawings.drawing(self._run(), program_id, int(upto), bool(dark))
        return drawn.model_dump(mode="json")

    @_reported
    def bloch(
        self, program_id: str, upto: int, dark: bool = False, outcome: str | None = None
    ) -> Payload:
        """Return Bloch spheres for the prefix or an ideal conditional state, as base64 PNG."""
        wanted = self._latest.want(program_id, int(upto))
        run = self._run()
        view = query.state(run, program_id, int(upto), still_wanted=wanted)
        missing = images.matplotlib_missing()
        if missing:
            return {"skipped": missing}
        vectors = view.bloch
        qubits = None
        if outcome is not None:
            remaining = view.remaining
            if remaining is None:
                return {"skipped": "no conditional state at this position"}
            branch = next((branch for branch in remaining.branches if branch.bits == outcome), None)
            if branch is None:
                return {"skipped": remaining.skipped or "this outcome has no conditional state"}
            vectors, qubits = branch.bloch, remaining.qubits
        elif view.skipped:
            return {"skipped": view.skipped}
        registers = next((p.qregs for p in run.programs if p.id == view.program), [])
        png = images.bloch(vectors, bool(dark), registers, qubits)
        return {"png_b64": base64.b64encode(png).decode("ascii")}

    @_reported
    def runs(self) -> Payload:
        """Return the runs in this run's directory, newest first."""
        path = self._path
        found = query.runs(path.parent)
        return {
            "runs": [r.model_dump(mode="json") for r in found], "current": str(path.resolve()),
            "trash_recovery": viewer.trash_recovery(),
        }

    @_reported
    def trash_runs(self, ids: list[str]) -> Payload:
        """Move selected recordings other than the one currently open to trash."""
        with self._baseline_scope():
            result = viewer.trash_runs(self._path, ids)
        self._baseline = result.baseline
        updated = self.runs()
        updated.update(moved=result.moved, errors=result.errors, baseline=result.baseline)
        return updated

    @_reported
    def watch_runs(self) -> Payload:
        """Return newer runs of the script and whether this recording's code changed."""
        path = self._path
        run = runfile.read(path)
        newer = viewer.newer_runs(path, run)
        return {
            "newer": [r.model_dump(mode="json") for r in newer],
            "source_changed": viewer.source_changed(run),
        }

    @_reported
    def open_run(self, ref: str) -> Payload:
        """Switch the window to another run in the same directory and return its overview."""
        self._path = query.resolve_run(ref, self._path.parent)
        return self.overview()

    @_reported
    def use_baseline(self, other: str) -> Payload:
        """Analyse this run again, compared with ``other`` as its baseline; return the overview."""
        path = self._path
        other_path = query.resolve_run(other, path.parent)
        with self._baseline_scope():
            overview = viewer.use_baseline(path, other_path)
        self._baseline = overview.baseline
        return _overview_payload(overview, runfile.read(path))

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
        with self._baseline_scope():
            self._path, code = viewer.rerun(self._path, self._run(), self._runner)
        return self.overview() | {"exit_code": code}
