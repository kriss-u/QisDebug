"""The six MCP tools, as plain functions over :mod:`qisdebug.core.query`.

The server (:mod:`.server`) only registers these; they are testable without
the ``mcp`` package. Every tool is stateless: runs live in files under the
workspace, and each call reads what it needs.

Rules every tool follows:

* **Findings first.** ``run`` returns ranked findings, not raw events.
* **Bounded replies.** Each reply is cut to about 8 KB by
  :func:`~qisdebug.core.query.fit`; lists keep their top entries and the
  reply says what was cut. Amplitudes are top-k only.
* **Workspace boundary.** Scripts and expectation files outside the
  workspace root are refused.
* **Secrets.** Run files are already redacted; every reply is scrubbed
  again, including the script's output.
* **Process model.** ``run`` starts ``qisdebug run --json`` in a child
  process with a timeout. On timeout the process group gets ``SIGTERM``,
  then ``SIGKILL`` five seconds later.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from .. import __version__
from ..core import comparison, query, runfile
from ..core.catalogue import checked
from ..core.checks.expectations import Expectation, ExpectationSet
from ..core.config import Config
from ..core.errors import QisDebugError
from ..core.model import ScriptError
from ..core.redact import Redactor

TOP_FINDINGS = 10
TAIL_LINES = 40
KILL_GRACE_SECONDS = 5
MAX_TIMEOUT_SECONDS = 3600


@dataclass(frozen=True)
class Workspace:
    """The directory tree the tools may touch, and where its runs are kept."""

    root: Path
    run_dir: Path

    @classmethod
    def at(cls, root: Path) -> Workspace:
        """Return the workspace rooted at ``root``; runs go where the environment says."""
        resolved = root.resolve()
        directory = Config.from_env().run_dir
        return cls(resolved, directory if directory.is_absolute() else resolved / directory)

    def inside(self, path: str | Path) -> Path:
        """Return ``path`` resolved against the root; raise if it leaves the workspace."""
        candidate = Path(path)
        resolved = (candidate if candidate.is_absolute() else self.root / candidate).resolve()
        if resolved != self.root and self.root not in resolved.parents:
            raise QisDebugError(f"{path} is outside the workspace root {self.root}")
        return resolved


def _reply(payload: dict[str, Any]) -> dict[str, Any]:
    """Scrub and size-cap a reply."""
    scrubbed = Redactor(Config.from_env().redact_patterns).scrub(payload, runfile.GENERATED_FIELDS)
    return query.fit(scrubbed)


def _error(error: Exception) -> dict[str, Any]:
    return _reply({"error": str(error)})


def _compact(run_path: Path, summary: dict[str, Any]) -> dict[str, Any]:
    findings = summary.get("findings", [])
    coverage = summary.get("coverage", {})
    checks = coverage.get("checks", {}) if isinstance(coverage, dict) else {}
    problems = sum(1 for f in findings if f.get("severity") == "problem")
    raised = summary.get("raised")
    exit_code = summary.get("exit_code")
    return {
        "run_id": query.run_id(run_path),
        "analysis": summary.get("analysis"),
        "exit_code": exit_code,
        "script_failed": exit_code not in (0, None) or raised is not None,
        "script_raised": raised,
        "verdict": {
            "problems": problems,
            "warnings": len(findings) - problems,
            "ignored": len(summary.get("ignored", [])),
        },
        "findings": [
            {
                "id": f.get("id"),
                "rule": f.get("rule"),
                "severity": f.get("severity"),
                "message": f.get("message"),
                "at": f"{f['at']['file']}:{f['at']['line']}" if f.get("at") else None,
            }
            for f in findings[:TOP_FINDINGS]
        ],
        "more_findings": max(0, len(findings) - TOP_FINDINGS),
        "skipped_checks": _not_checked(checks, raised),
        "hooks_not_attached": [
            name for name, ok in (coverage.get("hooks") or {}).items() if not ok
        ],
    }


def _not_checked(checks: dict[str, Any], raised: dict[str, Any] | None) -> dict[str, str]:
    """Return what was not checked: skipped checks, the script's exception, and n/a reasons.

    The n/a reasons are added only when no check ran at all.

    An agent is told never to call a script correct while this is non-empty,
    so a script that raised, or one in which nothing could be checked, must
    never come back with it empty.
    """
    found = {k: str(v) for k, v in checks.items() if str(v).startswith("skipped")}
    if raised is not None:
        found["script"] = ScriptError.model_validate(raised).describe()
    if not any(checked(str(v)) for v in checks.values()):
        found.update({k: str(v) for k, v in checks.items() if str(v).startswith("n/a")})
    return found


def _tail(text: str) -> list[str]:
    return text.splitlines()[-TAIL_LINES:]


def _split_output(stdout: str) -> tuple[str, dict[str, Any] | None]:
    """Separate the script's own output from the JSON summary ``qisdebug run`` prints last."""
    marker = stdout.rfind('{\n  "run"')
    if marker < 0:
        return stdout, None
    try:
        return stdout[:marker], json.loads(stdout[marker:])
    except json.JSONDecodeError:
        return stdout, None


def _terminate(process: subprocess.Popen[str]) -> None:
    """Stop the child's whole process group: SIGTERM, then SIGKILL after a grace period.

    Windows has no SIGTERM for a process tree, so ``taskkill /T /F`` ends
    it at once, while the child is alive to lead to the script it started.
    Stopping only the child would leave the script running and holding the
    output pipe open until it finished.
    """
    if sys.platform == "win32":
        subprocess.run(
            ["taskkill", "/T", "/F", "/PID", str(process.pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
    else:
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            return
    try:
        process.wait(KILL_GRACE_SECONDS)
    except subprocess.TimeoutExpired:
        if sys.platform == "win32":
            process.kill()
        else:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        process.wait()


@dataclass(frozen=True)
class RunOptions:
    """What ``run`` asks of ``qisdebug run`` beyond recording the script."""

    baseline: Path | None = None
    expect: Path | None = None
    save_baseline: bool = False


def _run_command(
    workspace: Workspace, script: Path, args: list[str], options: RunOptions = RunOptions()
) -> list[str]:
    """Return the ``qisdebug run --json`` command for ``script`` with ``options``."""
    extra = ["--baseline-run", str(options.baseline)] if options.baseline is not None else []
    if options.expect is not None:
        extra += ["--expect", str(options.expect)]
    if options.save_baseline:
        extra.append("--save-baseline")
    return [
        sys.executable,
        "-m",
        "qisdebug.cli",
        "run",
        "--json",
        "--dir",
        str(workspace.run_dir),
        *extra,
        str(script),
        *args,
    ]


def _environment() -> dict[str, str]:
    """Say which qisdebug and Python answer, so an agent can tell which install it is using."""
    return {"qisdebug_version": __version__, "python": sys.executable}


def _new_stderr(stderr: str, stdout_tail: list[str]) -> list[str]:
    """Return the stderr lines the reply does not already hold.

    ``qisdebug run --json`` copies the script's stdout to stderr as it runs,
    and prints its own ``qisdebug:`` status lines there; both are dropped,
    leaving what the script itself wrote to stderr, such as a traceback.
    """
    echoed: dict[str, int] = {}
    for line in stdout_tail:
        echoed[line] = echoed.get(line, 0) + 1
    kept = []
    for line in stderr.splitlines():
        if line.startswith("qisdebug: "):
            continue
        if echoed.get(line, 0) > 0:
            echoed[line] -= 1
            continue
        kept.append(line)
    return kept[-TAIL_LINES:]


def _baseline_path(workspace: Workspace, script: Path, baseline: str) -> Path:
    """Return the run file ``baseline`` names: ``saved`` for the script's saved baseline."""
    if baseline == "saved":
        return runfile.baseline_file(workspace.run_dir, script)
    return query.resolve_run(baseline, workspace.run_dir)


def _run_child(command: list[str], cwd: Path, timeout: float) -> tuple[str, str, bool]:
    """Run ``command``; return its stdout, stderr and whether it was stopped by the timeout."""
    environment = {k: v for k, v in os.environ.items() if k not in ("QISDEBUG", "QISDEBUG_PID")}
    with subprocess.Popen(
        command,
        cwd=cwd,
        env=environment,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=sys.platform != "win32",
    ) as process:
        try:
            stdout, stderr = process.communicate(timeout=timeout)
            return stdout or "", stderr or "", False
        except subprocess.TimeoutExpired:
            _terminate(process)
            stdout, stderr = process.communicate()
            return stdout or "", stderr or "", True


class RunRequest(BaseModel):
    """What ``run`` asks for beyond the script: its arguments, a timeout, and extras."""

    model_config = ConfigDict(extra="forbid")

    args: list[str] = Field(default_factory=list)
    timeout_s: float = 120
    baseline: str | None = None
    expect: str | None = None
    save_baseline: bool = False


def run(workspace: Workspace, script: str, request: RunRequest | None = None) -> dict[str, Any]:
    """Record and analyse ``script``; return its verdict, top findings and output tail.

    A ``script`` with glob characters (``*.py``, ``controls/*.py``) runs each
    match in turn and returns one summary row per script instead.
    """
    asked = request or RunRequest()
    try:
        if _is_pattern(script):
            return _reply(_run_many(workspace, script, asked))
        return _reply(_run_one(workspace, workspace.inside(script), script, asked))
    except QisDebugError as error:
        return _error(error)


def _is_pattern(script: str) -> bool:
    return any(char in script for char in "*?[")


def _run_one(
    workspace: Workspace, target: Path, script: str, asked: RunRequest
) -> dict[str, Any]:
    """Run one script and return its full reply."""
    if not target.is_file():
        raise QisDebugError(f"no script at {script}")
    timeout = max(1.0, min(float(asked.timeout_s), MAX_TIMEOUT_SECONDS))
    options = RunOptions(
        baseline=(
            _baseline_path(workspace, target, asked.baseline)
            if asked.baseline is not None
            else None
        ),
        expect=_expectations_file(workspace, asked.expect) if asked.expect is not None else None,
        save_baseline=asked.save_baseline,
    )
    stdout, stderr, timed_out = _run_child(
        _run_command(workspace, target, asked.args, options), workspace.root, timeout
    )
    reply = _run_reply(workspace, stdout, options.baseline)
    if asked.save_baseline and reply.get("run_id") is not None:
        saved = runfile.baseline_file(workspace.run_dir, target)
        reply["baseline_saved"] = str(saved) if saved.exists() else None
    reply.update(
        {
            "timed_out": timed_out,
            "timeout_s": timeout,
            "stderr_tail": _new_stderr(stderr, reply.get("stdout_tail", [])),
            **_environment(),
        }
    )
    return reply


def _run_many(workspace: Workspace, pattern: str, asked: RunRequest) -> dict[str, Any]:
    """Run every script ``pattern`` matches; return one compact row per script.

    A row keeps what tells scripts apart (its findings as ``rule severity
    line``, how many checks were skipped, whether it failed); ``run_id``
    leads to the rest. Baselines and expectations belong to one script, so
    they are refused here.
    """
    if asked.baseline is not None or asked.expect is not None or asked.save_baseline:
        raise QisDebugError("baseline, expect and save_baseline need a single script")
    matches = sorted(
        path
        for path in workspace.root.glob(pattern)
        if path.is_file() and path.suffix == ".py" and workspace.root in path.resolve().parents
    )
    if not matches:
        raise QisDebugError(f"no scripts match {pattern}")
    rows = []
    for path in matches:
        name = path.relative_to(workspace.root).as_posix()
        reply = _run_one(workspace, path, name, asked)
        rows.append(
            {
                "script": name,
                "run_id": reply.get("run_id"),
                "findings": [
                    f"{f['rule']} {f['severity']} {f['at'] or ''}".rstrip()
                    for f in reply.get("findings", [])
                ],
                "skipped": len(reply.get("skipped_checks", {})),
                "script_failed": reply.get("script_failed", True),
                "timed_out": reply.get("timed_out", False),
            }
        )
    return {
        "scripts": len(rows),
        "with_findings": sum(1 for row in rows if row["findings"]),
        "runs": rows,
        **_environment(),
    }


def _expectations_file(workspace: Workspace, path: str) -> Path:
    """Return the expectations file at ``path`` inside the workspace, checked to exist."""
    resolved = workspace.inside(path)
    if not resolved.is_file():
        raise QisDebugError(f"no expectations file at {path}")
    return resolved


def _run_reply(workspace: Workspace, stdout: str, compared: Path | None) -> dict[str, Any]:
    """Return the run's compact verdict (and baseline diff) from ``qisdebug run``'s stdout."""
    output, summary = _split_output(stdout)
    reply: dict[str, Any] = {"stdout_tail": _tail(output)}
    if summary is not None and summary.get("stdout_tail"):
        reply["stdout_tail"] = summary["stdout_tail"]
    if summary is None:
        reply["run_id"] = None
        reply["note"] = "the script ended without a run summary; see stderr"
        return reply
    run_path = Path(str(summary["run"]))
    reply |= _compact(run_path, summary)
    if summary.get("expectations") is not None:
        reply["expectations"] = summary["expectations"]
    if compared is not None and compared.exists():
        reply["baseline_diff"] = _diff(workspace, str(compared), query.run_id(run_path))
    return reply


def list_runs(workspace: Workspace, limit: int = 10) -> dict[str, Any]:
    """Return the newest runs with their verdicts."""
    summaries = query.runs(workspace.run_dir, limit=max(1, min(limit, 100)))
    return _reply(
        {
            "runs": [
                {
                    "run_id": s.id,
                    "script": s.script,
                    "started": s.started,
                    "analysis": s.analysis,
                    "problems": s.problems,
                    "warnings": s.warnings,
                }
                for s in summaries
            ],
            **_environment(),
        }
    )


def get_finding(workspace: Workspace, run_id: str, finding_id: str) -> dict[str, Any]:
    """Return one finding in full: evidence, source excerpt, call path, circuit and state.

    A finding that compares two circuits (E2, P5) also has ``comparison``:
    each side's circuit, the gate the finding points at there, its outcomes
    and the state just after that gate, and how close the two states are.
    """
    try:
        path, loaded = query.load(run_id, workspace.run_dir)
        detail = query.finding_detail(loaded, finding_id).model_dump(mode="json")
        compared = comparison.summary(path, loaded, finding_id)
        brief = compared.model_dump(mode="json") if compared else None
        return _reply(detail | {"comparison": brief})
    except QisDebugError as error:
        return _error(error)


def inspect(
    workspace: Workspace, run_id: str, at: str, stage: str = "built", top_k: int = 8
) -> dict[str, Any]:
    """Return what a source line (or ``circuit:op``) added and the top-k state after it."""
    try:
        if stage != "built":
            raise QisDebugError("only stage='built' can be inspected in this release")
        _, loaded = query.load(run_id, workspace.run_dir)
        view = query.ops_at(loaded, at, max(1, min(top_k, query.MAX_TOP_K)))
        return _reply(view.model_dump(mode="json"))
    except QisDebugError as error:
        return _error(error)


def check_expectation(
    workspace: Workspace,
    run_id: str,
    expectations: list[dict[str, Any]] | None = None,
    expect_file: str | None = None,
) -> dict[str, Any]:
    """Evaluate expected states, distributions or marginals at points of a run.

    The expectations come inline or from ``expect_file``, the JSON file
    ``qisdebug run --expect`` reads; paths in a file are relative to it.
    """
    try:
        if (expectations is None) == (expect_file is None):
            raise QisDebugError("give exactly one of expectations and expect_file")
        if expect_file is not None:
            source = _expectations_file(workspace, expect_file)
            parsed = ExpectationSet.model_validate_json(source.read_bytes()).expectations
            base = source.parent
        else:
            parsed = [Expectation.model_validate(item) for item in expectations or []]
            base = workspace.root
        for item in parsed:
            if item.equivalent_to is not None:
                workspace.inside(base / item.equivalent_to)
        _, loaded = query.load(run_id, workspace.run_dir)
        report = query.check_expectations(loaded, parsed, base)
        return _reply(report.model_dump(mode="json"))
    except (QisDebugError, ValueError) as error:
        return _error(error)


def _diff(workspace: Workspace, run_a: str, run_b: str) -> dict[str, Any]:
    path_a, loaded_a = query.load(run_a, workspace.run_dir)
    path_b, loaded_b = query.load(run_b, workspace.run_dir)
    return query.compare(
        loaded_a, loaded_b, query.run_id(path_a), query.run_id(path_b)
    ).model_dump(mode="json")


def diff_runs(workspace: Workspace, run_a: str, run_b: str) -> dict[str, Any]:
    """Compare two runs: first divergent op per circuit, size, depth and counts deltas."""
    try:
        return _reply(_diff(workspace, run_a, run_b))
    except QisDebugError as error:
        return _error(error)


def compare_circuits(workspace: Workspace, run_id: str, left: str, right: str) -> dict[str, Any]:
    """Compare two circuits in one run by name or recorded ID."""
    try:
        path, loaded = query.load(run_id, workspace.run_dir)
        result = comparison.summarize(comparison.circuits(path, loaded, left, right))
        return _reply(result.model_dump(mode="json"))
    except QisDebugError as error:
        return _error(error)
