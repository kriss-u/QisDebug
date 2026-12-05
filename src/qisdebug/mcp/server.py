"""Registering the tools with the MCP SDK. The only qisdebug module that imports ``mcp``.

Each registered function is a typed wrapper around :mod:`.tools`, bound to
the workspace the server was started in, so the SDK can derive the tool's
input schema from its signature. A reply that carries ``error`` (a script
that is not there, a line that added nothing) is raised as the SDK's
``ToolError``, so clients receive it as a failed call (``isError``), not as
a result.
"""

from __future__ import annotations

import functools
from collections.abc import Callable
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from .. import __version__
from . import tools

Tool = Callable[..., dict[str, Any]]

INSTRUCTIONS = """\
QisDebug records a Qiskit script without changing it and reports findings:
what looks wrong, the numbers behind it, and the user's line that caused it.

Workflow:
1. run(script) and read the findings.
2. For a finding that names a line, get_finding(run_id, finding_id), fix the
   code, run again, and confirm with diff_runs(old, new).
3. If there are no findings but the behaviour is wrong, write the intended
   state at a few source lines or functions (an expectations file works
   too) and call check_expectation; narrow down to the first failing point.
   inspect(run_id, "file.py:LINE") shows what a line built and the state
   after it. "file.py:my_function" anchors to a function, which survives
   edits that move lines.
4. To check a folder at once, run("*.py"): one row per script.

Any run_id may be "latest". Each reply says which qisdebug_version and
python answered.

Never report a script as correct while skipped_checks is non-empty: those
checks did not run. When script_failed is true the script did not finish
(script_raised gives the exception and the user's line), so the findings
cover only what ran before it. Treat warnings as leads, not conclusions.
Basis labels put qubit 0 on the right.
"""


def failing_on_error(tool: Tool) -> Tool:
    """Return ``tool`` with a reply that carries ``error`` raised as a ``ToolError``."""

    @functools.wraps(tool)
    def wrapper(*args: Any, **kwargs: Any) -> dict[str, Any]:
        reply = tool(*args, **kwargs)
        if "error" in reply:
            raise ToolError(str(reply["error"]))
        return reply

    return wrapper


def build(root: Path) -> MCPServer:
    """Return a server whose tools work inside ``root``."""
    workspace = tools.Workspace.at(root)
    server = MCPServer(name="qisdebug", instructions=INSTRUCTIONS, version=__version__)

    # The tool's parameters are its MCP input schema, so they stay flat here
    # rather than grouped into one object the agent would have to nest.
    def run(  # pylint: disable=too-many-arguments,too-many-positional-arguments
        script: str,
        args: list[str] | None = None,
        timeout_s: float = 120,
        baseline: str | None = None,
        expect: str | None = None,
        save_baseline: bool = False,
    ) -> dict[str, Any]:
        """Record and analyse a Python script in the workspace; return its ranked findings.

        ``script`` may be a glob (``*.py``, ``controls/*.py``): every match runs
        in turn and the reply has one row per script (its findings as ``rule
        severity file:line``) with its ``run_id``. ``baseline`` is a run id,
        ``latest``, or ``saved`` for the script's saved baseline: circuits whose
        outcomes differ from it are reported as E2 findings, and
        ``baseline_diff`` gives the first differing gate of each circuit.
        ``save_baseline`` keeps this run as the script's saved baseline.
        ``expect`` is an expectations JSON file (as ``qisdebug run --expect``)
        evaluated on the run; its report is under ``expectations``.
        """
        return tools.run(
            workspace,
            script,
            tools.RunRequest(
                args=args or [],
                timeout_s=timeout_s,
                baseline=baseline,
                expect=expect,
                save_baseline=save_baseline,
            ),
        )

    def list_runs(limit: int = 10) -> dict[str, Any]:
        """List recent runs with their verdicts, newest first, and which qisdebug answers."""
        return tools.list_runs(workspace, limit)

    def get_finding(run_id: str, finding_id: str) -> dict[str, Any]:
        """Return one finding with evidence, source excerpt, circuit excerpt and top-8 state."""
        return tools.get_finding(workspace, run_id, finding_id)

    def inspect(run_id: str, at: str, stage: str = "built", top_k: int = 8) -> dict[str, Any]:
        """Show what ``at`` added and the state after it.

        ``at`` is ``file.py:LINE``, ``file.py:FUNCTION`` (after that function's
        last gate), either with ``#K`` (the K-th time), or ``circuit:OP``.
        ``top_k`` is at most 64.
        """
        return tools.inspect(workspace, run_id, at, stage, top_k)

    def check_expectation(
        run_id: str,
        expectations: list[dict[str, Any]] | None = None,
        expect_file: str | None = None,
    ) -> dict[str, Any]:
        """Check intended behaviour at points of a run; report the first point that fails.

        Give ``expectations`` inline, or ``expect_file``: a JSON file
        ``{"expectations": [...]}`` in the workspace, as ``qisdebug run
        --expect`` reads. Each expectation is ``{"at": ..., ...}`` with exactly
        one of ``state`` (basis label -> [re, im]), ``distribution`` (key ->
        probability), ``marginals`` (qubit index -> P(1)) or ``equivalent_to``
        (a QPY or OpenQASM file in the workspace), and an optional ``atol``.
        ``at`` is ``file.py:LINE``, or ``file.py:FUNCTION`` for the state after
        that function's last gate, which survives edits that move lines;
        ``#K`` picks the K-th time.
        """
        return tools.check_expectation(workspace, run_id, expectations, expect_file)

    def diff_runs(run_a: str, run_b: str) -> dict[str, Any]:
        """Compare two runs: the first op that differs, with its line on each side, and counts."""
        return tools.diff_runs(workspace, run_a, run_b)

    def compare_circuits(run_id: str, left: str, right: str) -> dict[str, Any]:
        """Compare two circuits in one run by name or ID, with recorded outcomes and shot totals."""
        return tools.compare_circuits(workspace, run_id, left, right)

    for function in (
        run, list_runs, get_finding, inspect, check_expectation, diff_runs, compare_circuits,
    ):
        server.add_tool(failing_on_error(function))
    return server


def serve(root: Path) -> None:
    """Run the server on stdio until the client disconnects."""
    build(root).run("stdio")
