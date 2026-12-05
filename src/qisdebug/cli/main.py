"""The ``qisdebug`` console script.

Commands in this release:

* ``qisdebug run [options] (script.py | -m module) [args...]`` -- record a
  script without changing it. Arguments after the script that are not
  qisdebug's options are passed to the script. The script runs in a child
  process with ``QISDEBUG=1``; if this interpreter's ``.pth`` startup hook does
  not fire, the child starts the session through ``qisdebug._startup``
  instead. The script's exit code becomes this command's exit code.
  ``--gui`` or ``--tui`` then opens the run in the window or the terminal
  view at once, while it is analysed; ``--expect FILE`` also evaluates
  expectations, as ``qisdebug check`` does. ``--save-baseline`` keeps the
  run as the script's baseline; ``--baseline`` compares with it (check E2)
  and ``--baseline-run RUN`` with any other run. These options may also follow
  the script (``qisdebug run script.py --tui``); a ``--`` ends them, and
  everything after it goes to the script unchanged.
* ``qisdebug show [RUN] [--json]`` -- print the verdict: findings, skipped
  checks and coverage gaps. Analyses the run first if nothing else has.
  ``--finding ID`` prints one finding in full (evidence, source, circuit
  and state); ``--at FILE:LINE[#K]`` (or ``FILE:FUNCTION[#K]`` or
  ``CIRCUIT:OP``) prints what that line added and the state after it, with
  or without a finding. ``--gui`` opens the run in the qisdebug window (the
  ``gui`` extra) and ``--tui`` in the terminal view (the ``tui`` extra)
  instead.
* ``qisdebug check [RUN] --expect FILE`` -- evaluate expected states,
  distributions or marginals at source lines and report the first failing
  one.
* ``qisdebug runs`` -- list recorded runs, newest first.
* ``qisdebug diff RUN_A RUN_B`` -- compare two runs circuit by circuit.
* ``qisdebug analyze RUN [--force] [--baseline-run OTHER]`` -- run the checks
  on a run file again, optionally comparing it with another run (E2).
* ``qisdebug dump [RUN]`` -- print a run file as indented JSON.
* ``qisdebug doctor`` -- report versions, extras, the startup hook and which
  hook layers attach on the installed Qiskit.
* ``qisdebug skill install --agent AGENT [--global] [--link] [--force]`` --
  copy the coding-agent skill shipped with qisdebug to where Claude Code,
  Codex or Antigravity looks for skills, in this project or (``--global``)
  for all projects. ``qisdebug skill path`` prints the shipped folder.

``RUN`` is a path, a run id (the file name without ``.qdrun``) or a unique
prefix of one, and defaults to the newest run in the run directory. Every
command takes ``--json`` and prints the query result as-is.
"""

from __future__ import annotations

import argparse
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections import deque
from collections.abc import Callable, Sequence
from pathlib import Path

from pydantic import ValidationError

from .._runtime import interpreter_state, is_wasm
from ..core import analyzer, comparison, query, recordings, runfile, session, viewer
from ..core.checks.expectations import Expectation, ExpectationSet
from ..core.config import Config
from ..core.redact import Redactor
from ..core.errors import QisDebugError
from ..core.model import Run
from . import _embedded, render, skill
from .render import verdict

EXIT_FINDINGS = 3
EXIT_INTERRUPTED = 130
_WINDOWS_CONTROL_C_EXIT = 0xC000013A
TAIL_LINES = 40


def _run_options(parser: argparse.ArgumentParser) -> None:
    """Add ``qisdebug run``'s own options, which may come before or after the script."""
    parser.add_argument(
        "--json",
        action="store_true",
        help="print only a JSON summary on stdout (the script's own output goes to stderr)",
    )
    parser.add_argument(
        "--dir", type=Path, help="directory for the run file (default .qisdebug/runs)"
    )
    parser.add_argument(
        "--fail-on-findings",
        action="store_true",
        help=f"exit {EXIT_FINDINGS} when a problem is found",
    )
    parser.add_argument("--gui", action="store_true", help="then open the run in the window")
    parser.add_argument("--tui", action="store_true", help="then open the run in the terminal")
    parser.add_argument("--expect", type=Path, help="also evaluate this expectations JSON file")
    parser.add_argument(
        "--save-baseline", action="store_true", help="keep this run as the script's baseline"
    )
    parser.add_argument(
        "--baseline", action="store_true", help="compare with the script's saved baseline (E2)"
    )
    parser.add_argument(
        "--baseline-run", metavar="RUN", help="compare with this run file or run id instead"
    )


def _after_script_parser() -> argparse.ArgumentParser:
    """Return a parser for ``run``'s options among the script's arguments.

    Abbreviations are off, so a script's own ``--d`` is never read as ``--dir``.
    """
    parser = argparse.ArgumentParser(prog="qisdebug run", add_help=False, allow_abbrev=False)
    _run_options(parser)
    return parser


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="qisdebug", description="Findings-first debugger for Qiskit."
    )
    parser.add_argument("-V", "--version", action="store_true", help="print the version and exit")
    commands = parser.add_subparsers(dest="command")

    run = commands.add_parser(
        "run",
        help="record a script without changing it",
        epilog="qisdebug's options may also follow the script; "
        "everything after -- goes to the script unchanged.",
    )
    _run_options(run)
    run.add_argument("-m", dest="module", help="run a module, as python -m does")
    run.add_argument("target", nargs=argparse.REMAINDER, help="script.py [args...], or args for -m")

    show = commands.add_parser("show", help="print a run's findings")
    show.add_argument("run", nargs="?")
    show.add_argument("--json", action="store_true")
    target = show.add_mutually_exclusive_group()
    target.add_argument(
        "--finding",
        metavar="ID",
        help="one finding in full: its id (S1-1), its rule when only one has it (S1), or number",
    )
    target.add_argument(
        "--at",
        metavar="FILE:LINE[#K]",
        help="what a line (or FILE:FUNCTION, CIRCUIT:OP) added, and the state",
    )
    target.add_argument("--gui", action="store_true", help="open the run in the qisdebug window")
    target.add_argument("--tui", action="store_true", help="open the run in the terminal view")
    show.add_argument("--program", help="with --at: the circuit, when a line built several")
    show.add_argument("--top-k", type=int, default=query.DEFAULT_TOP_K, help="amplitudes shown")

    check = commands.add_parser("check", help="evaluate expectations at points of a run")
    check.add_argument("run", nargs="?")
    check.add_argument("--expect", type=Path, required=True, help="expectations JSON file")
    check.add_argument("--json", action="store_true")

    runs = commands.add_parser("runs", help="list recorded runs")
    runs.add_argument("--limit", type=int, default=20)
    runs.add_argument("--json", action="store_true")

    diff = commands.add_parser("diff", help="compare two runs")
    diff.add_argument("run_a")
    diff.add_argument("run_b")
    diff.add_argument("--json", action="store_true")

    _compare_arguments(commands.add_parser("compare", help="compare two circuits in one run"))

    analyze = commands.add_parser("analyze", help="run the checks on a run file")
    analyze.add_argument("run")
    analyze.add_argument(
        "--force", action="store_true", help="analyse again even if already analysed"
    )
    analyze.add_argument(
        "--baseline-run", metavar="RUN", help="also compare with this run (E2); analyses again"
    )

    dump = commands.add_parser("dump", help="print a run file as JSON")
    dump.add_argument("run", nargs="?", type=Path)

    doctor = commands.add_parser("doctor", help="check the installation")
    doctor.add_argument("--json", action="store_true")

    skill_parser = commands.add_parser("skill", help="install the skill for a coding agent")
    actions = skill_parser.add_subparsers(dest="skill_command", required=True)
    path = actions.add_parser("path", help="print the folder holding the shipped skill")
    path.add_argument("--json", action="store_true")
    install = actions.add_parser(
        "install", help="copy the skill to where a coding agent looks for skills"
    )
    install.add_argument("--agent", required=True, choices=list(skill.AGENTS))
    install.add_argument(
        "--global",
        dest="everywhere",
        action="store_true",
        help="install for all projects, under your home folder",
    )
    install.add_argument(
        "--link", action="store_true", help="symlink to the shipped folder instead of copying"
    )
    install.add_argument(
        "--force", action="store_true", help="replace an earlier install of the skill"
    )
    install.add_argument("--json", action="store_true")
    return parser


def _tolerant_output() -> None:
    """Print characters the console cannot encode as ``?`` instead of raising.

    Output carries kets (``|01⟩``) and the user's own source lines, which a
    legacy Windows code page, or a pipe opened with one, cannot always encode.
    """
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper) and stream.errors == "strict":
            stream.reconfigure(errors="replace")


def _compare_arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("run")
    parser.add_argument("left")
    parser.add_argument("right")
    parser.add_argument("--json", action="store_true")


def main(argv: Sequence[str] | None = None) -> int:
    """Run the ``qisdebug`` command line and return its exit code."""
    if is_wasm():
        with interpreter_state():
            return _main(argv)
    return _main(argv)


def _main(argv: Sequence[str] | None) -> int:
    session.discard()
    _tolerant_output()
    parser = _parser()
    args = parser.parse_args(list(sys.argv[1:] if argv is None else argv))
    if args.version:
        print(f"qisdebug {_version()}")
        return 0
    handler = COMMANDS.get(args.command or "")
    if handler is None:
        parser.print_help()
        return 2
    try:
        code = handler(args)
    except KeyboardInterrupt:
        code = EXIT_INTERRUPTED
    except QisDebugError as error:
        print(f"qisdebug: {error}", file=sys.stderr)
        return 2
    if code == EXIT_INTERRUPTED:
        print("qisdebug: Interrupted", file=sys.stderr)
    return code


def _analyze(args: argparse.Namespace) -> int:
    path = query.resolve_run(args.run)
    config = None
    if args.baseline_run is not None:
        config = Config(baseline=query.resolve_run(args.baseline_run, path.parent))
    run = analyzer.analyze(path, force=args.force or config is not None, config=config)
    render.emit(verdict(run, path))
    return 0 if run.manifest.analysis.state == "done" else 1


def _dump(args: argparse.Namespace) -> int:
    print(runfile.dump_json(query.resolve_run(args.run)))
    return 0


def _print_json(payload: object) -> None:
    print(json.dumps(payload, indent=2))


def _version() -> str:
    from .. import __version__

    return __version__


def startup_hook_fires() -> bool:
    """Return whether ``QISDEBUG`` starts a session in this interpreter (the ``.pth`` hook)."""
    if is_wasm():
        return False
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


def _split_options(args: argparse.Namespace, script_args: list[str]) -> list[str]:
    """Move ``run``'s options found among ``script_args`` into ``args``; return the script's own.

    Only arguments before a ``--`` are read; the ``--`` is dropped and
    everything after it goes to the script unchanged, for a script whose own
    options share a name with one of qisdebug's.
    """
    cut = script_args.index("--") if "--" in script_args else len(script_args)
    found, rest = _after_script_parser().parse_known_args(script_args[:cut])
    for name, value in vars(found).items():
        if value not in (None, False):
            setattr(args, name, value)
    return rest + script_args[cut + 1 :]


def _script_command(args: argparse.Namespace) -> list[str]:
    """Return the command that runs the script, taking ``run``'s options out of its arguments."""
    target: list[str] = list(args.target)
    if target and target[0] == "--":
        target = target[1:]
    if args.module is None and not target:
        raise QisDebugError("run needs a script, or -m module")
    if args.module is None and not Path(target[0]).is_file():
        raise QisDebugError(f"no script {target[0]} in {Path.cwd()}")
    entry = ["-m", args.module] if args.module else [target[0]]
    script_args = _split_options(args, target if args.module else target[1:])
    if args.gui and args.tui:
        raise QisDebugError("run takes --gui or --tui, not both")
    return [*entry, *script_args]


def _baseline_file(args: argparse.Namespace, script: list[str]) -> Path:
    """Return where the script's saved baseline lives (see :func:`.runfile.baseline_file`)."""
    run_dir = args.dir if args.dir is not None else Config.from_env().run_dir
    if script[0] == "-m":
        return runfile.baseline_file(run_dir, module=script[1])
    return runfile.baseline_file(run_dir, Path(script[0]))


def _choose_baseline(args: argparse.Namespace, script: list[str]) -> Path | None:
    """Return the run to compare with (``--baseline`` or ``--baseline-run``), if any.

    It goes in ``QISDEBUG_BASELINE`` so that whichever process analyses the
    run (this one, the window or the terminal view) compares with it.
    """
    if args.baseline and args.baseline_run:
        raise QisDebugError("run takes --baseline or --baseline-run, not both")
    chosen = None
    if args.baseline:
        chosen = _baseline_file(args, script)
        if not chosen.is_file():
            target = " ".join(script[:2] if script[0] == "-m" else script[:1])
            raise QisDebugError(
                f"no baseline saved for {target} (looked for {chosen}); run the version "
                f"you trust once with `qisdebug run --save-baseline {target}`, then again "
                "with --baseline"
            )
    elif args.baseline_run:
        directory = args.dir.resolve() if args.dir is not None else None
        chosen = query.resolve_run(args.baseline_run, directory).resolve()
    if chosen is not None:
        os.environ["QISDEBUG_BASELINE"] = str(chosen)
    return chosen


def _save_baseline(args: argparse.Namespace, script: list[str], run_path: Path) -> None:
    """Copy the run to the script's baseline file and say so."""
    target = _baseline_file(args, script)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(run_path, target)
    print(f"qisdebug: saved as the baseline -> {target}", file=sys.stderr)


def _run_script(command: list[str], environment: dict[str, str], tail: deque[str] | None) -> int:
    """Run the script and return its exit code.

    With ``tail`` (``--json``), stdout must hold only the summary, so the
    script's own output is passed on to stderr as it comes, and its last
    lines are kept in ``tail`` for the summary's ``stdout_tail``.
    """
    if is_wasm():
        return _embedded.run_script(command[3:], environment, tail)
    if tail is None:
        return subprocess.run(command, env=environment, check=False).returncode
    with subprocess.Popen(
        command, env=environment, stdout=subprocess.PIPE, text=True, errors="replace"
    ) as process:
        for line in process.stdout or ():
            sys.stderr.write(line)
            sys.stderr.flush()
            tail.append(line.rstrip("\n"))
        return process.wait()


def _finalize_recording(stage: Path, target: Path, code: int) -> Path:
    """Save the recording after the script's actual exit code is known."""
    run = runfile.read(stage)
    run.manifest.exit_code = code
    saved = recordings.save(run, target, Redactor(Config.from_env().redact_patterns))
    status = "unchanged; reusing" if saved.reused else "recorded"
    print(f"qisdebug: {status} -> {saved.path}", file=sys.stderr)
    return saved.path


def _record_script(
    command: list[str], directory: Path | None, tail: deque[str] | None
) -> tuple[Path | None, int]:
    """Run the child and save or reuse its recording once it exits."""
    with tempfile.TemporaryDirectory(prefix="qisdebug-run-") as scratch:
        report = Path(scratch) / "run-path"
        stage = Path(scratch) / "recording.qdrun"
        environment = {
            **os.environ,
            "QISDEBUG": "1",
            "QISDEBUG_ANALYZE": "parent",
            "QISDEBUG_RUN_REPORT": str(report),
            recordings.STAGE_VARIABLE: str(stage),
        }
        environment.pop("QISDEBUG_PID", None)
        if directory is not None:
            environment["QISDEBUG_DIR"] = str(directory.resolve())
        try:
            returncode = _run_script(command, environment, tail)
            code = returncode if returncode >= 0 else 128 - returncode
            if sys.platform == "win32" and returncode == _WINDOWS_CONTROL_C_EXIT:
                code = EXIT_INTERRUPTED
        except KeyboardInterrupt:
            code = EXIT_INTERRUPTED
        if report.is_file():
            target = Path(report.read_text(encoding="utf-8"))
            if stage.is_file():
                return _finalize_recording(stage, target, code), code
            if target.is_file():
                return target, code
        return None, code


def _run(args: argparse.Namespace) -> int:
    script = _script_command(args)
    _choose_baseline(args, script)
    command = [sys.executable, *script]
    if not startup_hook_fires():
        command = [sys.executable, "-m", "qisdebug._startup", *script]
    tail: deque[str] = deque(maxlen=TAIL_LINES)
    run_path, code = _record_script(command, args.dir, tail if args.json else None)
    if run_path is None:
        if code != EXIT_INTERRUPTED:
            print("qisdebug: the script ended without writing a run file", file=sys.stderr)
        return code
    if result := os.environ.get(recordings.RESULT_VARIABLE):
        Path(result).write_text(str(run_path), encoding="utf-8")
    expectations = _expectations(args.expect) if args.expect is not None else None
    if code != EXIT_INTERRUPTED and (args.gui or args.tui):
        viewer.open_view(run_path, "gui" if args.gui else "tui")
    run = analyzer.ensure_analyzed(run_path)
    report = (
        query.check_expectations(run, expectations, args.expect.parent.resolve())
        if expectations is not None and args.expect is not None
        else None
    )
    if args.json:
        summary = _summary(run, run_path, code)
        redactor = Redactor(Config.from_env().redact_patterns)
        summary["stdout_tail"] = [redactor.scrub_text(line) for line in tail]
        if report is not None:
            summary["expectations"] = report.model_dump(mode="json")
        print(json.dumps(summary, indent=2))
    else:
        render.emit(verdict(run, run_path), sys.stderr)
        if report is not None:
            render.emit(render.expectation_report(report), sys.stderr)
    if args.save_baseline:
        _save_baseline(args, script, run_path)
    failed = any(f.severity == "problem" for f in run.findings) or bool(report and report.failed)
    if args.fail_on_findings and failed and code == 0:
        return EXIT_FINDINGS
    return code


def _show(args: argparse.Namespace) -> int:
    if args.gui or args.tui:
        return viewer.open_view(query.resolve_run(args.run), "gui" if args.gui else "tui")
    path, run = query.load(args.run)
    if args.finding is not None:
        detail = query.finding_detail(run, args.finding, args.top_k)
        compared = comparison.summary(path, run, args.finding)
        if args.json:
            brief = compared.model_dump(mode="json") if compared else None
            _print_json(detail.model_dump(mode="json") | {"comparison": brief})
        else:
            render.emit(render.finding_detail(detail))
            if compared is not None:
                render.emit(render.comparison_summary(compared))
        return 0
    if args.at is not None:
        view = query.ops_at(run, args.at, args.top_k, args.program)
        if args.json:
            _print_json(view.model_dump(mode="json"))
        else:
            render.emit(render.ops_at(view))
        return 0
    if args.json:
        _print_json(_summary(run, path, run.manifest.exit_code))
    else:
        render.emit(verdict(run, path))
    return 0


def _expectations(path: Path) -> list[Expectation]:
    """Return the expectations in the JSON file at ``path``."""
    try:
        return ExpectationSet.model_validate_json(path.read_bytes()).expectations
    except OSError as error:
        raise QisDebugError(f"cannot read {path}: {error}") from error
    except ValidationError as error:
        raise QisDebugError(f"{path} is not a valid expectations file: {error}") from error


def _check(args: argparse.Namespace) -> int:
    expectations = _expectations(args.expect)
    _, run = query.load(args.run)
    report = query.check_expectations(run, expectations, args.expect.parent.resolve())
    if args.json:
        _print_json(report.model_dump(mode="json"))
    else:
        render.emit(render.expectation_report(report))
    return EXIT_FINDINGS if report.failed else 0


def _runs(args: argparse.Namespace) -> int:
    summaries = query.runs(limit=args.limit)
    if args.json:
        _print_json([summary.model_dump(mode="json") for summary in summaries])
    else:
        render.emit(render.run_list(summaries))
    return 0


def _diff(args: argparse.Namespace) -> int:
    path_a, run_a = query.load(args.run_a)
    path_b, run_b = query.load(args.run_b)
    result = query.compare(run_a, run_b, query.run_id(path_a), query.run_id(path_b))
    if args.json:
        _print_json(result.model_dump(mode="json"))
    else:
        render.emit(render.run_diff(result))
    return 0


def _compare(args: argparse.Namespace) -> int:
    path, run = query.load(args.run)
    result = comparison.summarize(comparison.circuits(path, run, args.left, args.right))
    if args.json:
        _print_json(result.model_dump(mode="json"))
    else:
        render.emit(render.comparison_summary(result))
    return 0


def _summary(run: Run, path: Path, exit_code: int | None) -> dict[str, object]:
    return {
        "run": str(path),
        "run_id": query.run_id(path),
        "exit_code": exit_code,
        "raised": run.manifest.raised.model_dump(mode="json") if run.manifest.raised else None,
        "programs": len(run.programs),
        "ops": len(run.ops),
        "transpiles": len(run.transpiles),
        "executions": len(run.executions),
        "analysis": run.manifest.analysis.state,
        "findings": [finding.model_dump(mode="json") for finding in run.findings],
        "ignored": [finding.model_dump(mode="json") for finding in run.ignored],
        "coverage": run.coverage.model_dump(mode="json"),
    }


def _doctor(args: argparse.Namespace) -> int:
    as_json = bool(args.json)
    from importlib import metadata

    versions: dict[str, str | None] = {}
    for name in (
        "qisdebug",
        "qiskit",
        "qiskit-aer",
        "pywebview",
        "pygments",
        "matplotlib",
        "pylatexenc",
        "mcp",
        "rich",
        "textual",
        "mqt.qcec",
    ):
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


def _skill(args: argparse.Namespace) -> int:
    if args.skill_command == "path":
        folder = skill.source()
        if args.json:
            _print_json({"path": str(folder)})
        else:
            print(folder)
        return 0
    done = skill.install(
        skill.InstallRequest(
            agent=args.agent, everywhere=args.everywhere, link=args.link, force=args.force
        )
    )
    if args.json:
        _print_json(done.model_dump(mode="json"))
    else:
        how = "linked" if done.linked else "installed"
        print(f"qisdebug: {how} the skill for {done.agent} in {done.path}")
    return 0


COMMANDS: dict[str, Callable[[argparse.Namespace], int]] = {
    "run": _run,
    "show": _show,
    "check": _check,
    "runs": _runs,
    "diff": _diff,
    "compare": _compare,
    "analyze": _analyze,
    "dump": _dump,
    "doctor": _doctor,
    "skill": _skill,
}
