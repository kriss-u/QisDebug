"""The ``qisdebug`` console script.

Commands in this release:

* ``qisdebug run [options] (script.py | -m module) [args...]`` -- record a
  script without changing it. qisdebug's own options come before the script;
  everything after it is passed to the script. The script runs in a child
  process with ``QISDEBUG=1``; if this interpreter's ``.pth`` startup hook does
  not fire, the child starts the session through ``qisdebug._startup``
  instead. The script's exit code becomes this command's exit code.
* ``qisdebug dump [RUN]`` -- print a run file as indented JSON.
* ``qisdebug doctor`` -- report versions, extras, the startup hook and which
  hook layers attach on the installed Qiskit.

``RUN`` defaults to the newest run in the run directory.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

from ..core import runfile, session
from ..core.config import Config
from ..core.errors import QisDebugError
from ..core.model import Run

EXIT_FINDINGS = 3
EXIT_INTERRUPTED = 130


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="qisdebug", description="Findings-first debugger for Qiskit."
    )
    parser.add_argument("-V", "--version", action="store_true", help="print the version and exit")
    commands = parser.add_subparsers(dest="command")

    run = commands.add_parser("run", help="record a script without changing it")
    run.add_argument("--json", action="store_true", help="print a JSON summary on stdout")
    run.add_argument("--dir", type=Path, help="directory for the run file (default .qisdebug/runs)")
    run.add_argument(
        "--fail-on-findings",
        action="store_true",
        help=f"exit {EXIT_FINDINGS} when a problem is found",
    )
    run.add_argument("-m", dest="module", help="run a module, as python -m does")
    run.add_argument("target", nargs=argparse.REMAINDER, help="script.py [args...], or args for -m")

    dump = commands.add_parser("dump", help="print a run file as JSON")
    dump.add_argument("run", nargs="?", type=Path)

    doctor = commands.add_parser("doctor", help="check the installation")
    doctor.add_argument("--json", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the ``qisdebug`` command line and return its exit code."""
    session.discard()
    args = _parser().parse_args(list(sys.argv[1:] if argv is None else argv))
    if args.version:
        print(f"qisdebug {_version()}")
        return 0
    try:
        if args.command == "run":
            return _run(args)
        if args.command == "dump":
            print(runfile.dump_json(_resolve_run(args.run)))
            return 0
        if args.command == "doctor":
            return _doctor(args.json)
    except QisDebugError as error:
        print(f"qisdebug: {error}", file=sys.stderr)
        return 2
    _parser().print_help()
    return 2


def _version() -> str:
    from .. import __version__

    return __version__


def _resolve_run(path: Path | None) -> Path:
    if path is not None:
        return path
    return runfile.latest(Config.from_env().run_dir)


def startup_hook_fires() -> bool:
    """Return whether ``QISDEBUG`` starts a session in this interpreter (the ``.pth`` hook)."""
    environment = {**os.environ, "QISDEBUG": "probe"}
    environment.pop("QISDEBUG_PID", None)
    probe = subprocess.run(
        [sys.executable, "-c", "pass"],
        env=environment,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    from .._startup import PROBE_MARKER

    return PROBE_MARKER in probe.stderr


def _run(args: argparse.Namespace) -> int:
    target: list[str] = list(args.target)
    if target and target[0] == "--":
        target = target[1:]
    if args.module is None and not target:
        print("qisdebug run: give a script, or -m module", file=sys.stderr)
        return 2
    entry = ["-m", args.module] if args.module else [target[0]]
    script_args = target if args.module else target[1:]
    command = [sys.executable, *entry, *script_args]
    if not startup_hook_fires():
        command = [sys.executable, "-m", "qisdebug._startup", *entry, *script_args]

    with tempfile.TemporaryDirectory(prefix="qisdebug-run-") as scratch:
        report = Path(scratch) / "run-path"
        environment = {
            **os.environ,
            "QISDEBUG": "1",
            "QISDEBUG_ANALYZE": "parent",
            "QISDEBUG_RUN_REPORT": str(report),
        }
        environment.pop("QISDEBUG_PID", None)
        if args.dir is not None:
            environment["QISDEBUG_DIR"] = str(args.dir.resolve())
        try:
            completed = subprocess.run(command, env=environment, check=False)
            code = completed.returncode if completed.returncode >= 0 else 128 - completed.returncode
        except KeyboardInterrupt:
            code = EXIT_INTERRUPTED
        run_path = Path(report.read_text(encoding="utf-8")) if report.exists() else None

    if run_path is None:
        print("qisdebug: the script ended without writing a run file", file=sys.stderr)
        return code
    run = runfile.read(run_path)
    if args.json:
        print(json.dumps(_summary(run, run_path, code), indent=2))
    else:
        print(_summary_line(run, run_path), file=sys.stderr)
    return code


def _summary(run: Run, path: Path, exit_code: int) -> dict[str, object]:
    return {
        "run": str(path),
        "exit_code": exit_code,
        "programs": len(run.programs),
        "ops": len(run.ops),
        "transpiles": len(run.transpiles),
        "executions": len(run.executions),
        "analysis": run.manifest.analysis.state,
        "findings": [finding.model_dump(mode="json") for finding in run.findings],
        "coverage": run.coverage.model_dump(mode="json"),
    }


def _summary_line(run: Run, path: Path) -> str:
    hooks = ", ".join(name for name, ok in run.coverage.hooks.items() if not ok)
    gaps = f"; layers not attached: {hooks}" if hooks else ""
    return (
        f"qisdebug: recorded {len(run.programs)} circuits, {len(run.ops)} ops, "
        f"{len(run.transpiles)} transpiles, {len(run.executions)} executions{gaps}\n"
        f"qisdebug: analysis: {run.manifest.analysis.state} -> {path}"
    )


def _doctor(as_json: bool) -> int:
    from importlib import metadata

    versions: dict[str, str | None] = {}
    for name in ("qisdebug", "qiskit", "qiskit-aer", "pywebview", "mcp", "rich", "mqt.qcec"):
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            versions[name] = None
    with tempfile.TemporaryDirectory(prefix="qisdebug-doctor-") as scratch:
        active = session.start(run_dir=scratch)
        report = active.report
        session.discard()
    result = {
        "python": sys.version.split()[0],
        "versions": versions,
        "startup_hook": startup_hook_fires(),
        "hooks": report.hooks,
        "missing_targets": report.missing,
        "run_dir": str(Config.from_env().run_dir),
    }
    if as_json:
        print(json.dumps(result, indent=2))
        return 0
    print(f"python {result['python']}")
    for name, version in versions.items():
        print(f"  {name:<12} {version or 'not installed'}")
    print(
        "startup hook (QISDEBUG=1): "
        + (
            "fires"
            if result["startup_hook"]
            else "does not fire; qisdebug run uses qisdebug._startup"
        )
    )
    print("hook layers:")
    for name, ok in report.hooks.items():
        print(f"  {name:<26} {'attached' if ok else 'NOT attached'}")
    for missing in report.missing:
        print(f"  missing target: {missing}")
    print(f"run directory: {result['run_dir']}")
    return 0
