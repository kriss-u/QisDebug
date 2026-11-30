"""Run QisDebug on the LintQ programs, each in a sandbox, and save what it reported.

Usage, from the repository root::

    python bench/lintq/run.py select DATA OUT       # choose the programs
    python bench/lintq/run.py run DATA OUT [--limit N] [--workers N]
    python bench/lintq/run.py summary OUT

``DATA`` is the unpacked ``exp_v08`` folder of the LintQ dataset
(https://figshare.com/articles/dataset/LintQ_Dataset/22350592); ``OUT`` is
any folder for the results. The programs are not copied into this
repository: ``programs.json`` names each by its GitHub URL and a hash.

Each program runs under ``qisdebug run --json`` inside macOS ``sandbox-exec``
with no network access, writes allowed only in its own scratch folder, and a
time limit. ``compat/`` maps the Qiskit 0.x names the programs use onto
Qiskit 2 without changing their circuits.
"""

from __future__ import annotations

import argparse
import ast
import csv
import hashlib
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import warnings
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

HERE = Path(__file__).resolve().parent
COMPAT = HERE / "compat"
PROGRAMS = HERE / "programs.json"
LABELS = HERE / "labels.json"
TIMEOUT = 60
IBM = re.compile(r"IBMQ|QiskitRuntimeService|enable_account|save_account|load_account|IBMProvider")
RUNS = re.compile(r"\bexecute\(|\.run\(")
SANDBOX = """(version 1)
(allow default)
(deny network*)
(allow network* (remote unix-socket))
(deny file-write*)
(allow file-write* (subpath "{work}") (regex #"^/dev/"))
"""


class Program(BaseModel):
    """One chosen LintQ program: its file name in the dataset, where it came from, and its hash."""

    id: str
    url: str
    sha256: str


class Finding(BaseModel):
    """One finding QisDebug reported on a program."""

    rule: str
    severity: str
    line: int | None
    message: str


class Outcome(BaseModel):
    """What happened when one program ran under QisDebug."""

    id: str
    status: Literal["recorded", "script_error", "timeout", "qisdebug_error"]
    exit_code: int | None = None
    error: str | None = None
    executions: int = 0
    checks_ran: int = 0
    findings: list[Finding] = []


class Label(BaseModel):
    """A hand label for one finding: whether it points at a real problem, and why."""

    program: str
    rule: str
    line: int | None
    label: Literal["bug", "harmless", "wrong"]
    why: str


def chosen(path: Path) -> bool:
    """Return whether a program can run offline: it parses, runs a circuit, needs no IBM account."""
    text = path.read_text(errors="replace")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", SyntaxWarning)
            ast.parse(text)
    except SyntaxError:
        return False
    if IBM.search(text) or not RUNS.search(text):
        return False
    return "unittest" not in text and "def test_" not in text


def select(data: Path) -> None:
    """Write ``programs.json``: every program in the dataset that :func:`chosen` keeps."""
    with (data / "df_summary.csv").open(newline="", encoding="utf-8") as handle:
        urls = {row["unique_id"]: row["html_url"] for row in csv.DictReader(handle)}
    programs = [
        Program(
            id=path.name,
            url=urls.get(path.name, ""),
            sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        )
        for path in sorted((data / "files_selected").glob("*.py"))
        if chosen(path)
    ]
    PROGRAMS.write_text(
        json.dumps([p.model_dump() for p in programs], indent=1) + "\n", encoding="utf-8"
    )
    print(f"{len(programs)} programs chosen")


def _last_error(stderr: str) -> str | None:
    """Return the last exception line of a traceback, or None."""
    pattern = re.compile(r"^[A-Za-z_.]+(Error|Exception|Exit)\b")
    lines = [line for line in stderr.splitlines() if pattern.match(line)]
    return lines[-1][:300] if lines else None


def _raised(raised: dict[str, str] | None) -> str | None:
    """Return the exception a program raised, as ``Type: message``."""
    if not raised:
        return None
    return f"{raised.get('type')}: {str(raised.get('message', ''))[:200]}"


def run_one(data: Path, program: Program, out: Path) -> Outcome:
    """Run one program under QisDebug in a sandbox and return what it reported."""
    with tempfile.TemporaryDirectory(prefix="lintq-", dir=out) as scratch:
        work = Path(scratch).resolve()
        shutil.copy(data / "files_selected" / program.id, work / program.id)
        profile = SANDBOX.format(work=work)
        env = {
            "PATH": os.environ.get("PATH", ""),
            "HOME": str(work),
            "TMPDIR": str(work),
            "PYTHONPATH": str(COMPAT),
            "QISDEBUG_EXCLUDE": f"{COMPAT}/*",
            "MPLBACKEND": "Agg",
            "MPLCONFIGDIR": str(work),
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        command = [
            "sandbox-exec", "-p", profile, sys.executable, "-m", "qisdebug.cli",
            "run", "--json", "--dir", str(work / "runs"), program.id,
        ]
        with subprocess.Popen(
            command,
            cwd=work,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            start_new_session=True,
        ) as process:
            try:
                stdout, stderr = process.communicate(timeout=TIMEOUT)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid, signal.SIGKILL)
                process.communicate()
                return Outcome(id=program.id, status="timeout")
    return _outcome(program.id, stdout, stderr, work)


def _scrub(text: str | None, work: Path) -> str | None:
    """Replace this machine's Python prefix and the scratch folder in ``text``."""
    if text is None:
        return None
    return text.replace(str(work), "<work>").replace(sys.prefix, "<python>")


def _outcome(program: str, stdout: str, stderr: str, work: Path) -> Outcome:
    """Turn ``qisdebug run --json`` output into an :class:`Outcome`, without local paths."""
    try:
        report = json.loads(stdout)
    except json.JSONDecodeError:
        error = _last_error(stderr) or stderr[-300:]
        return Outcome(id=program, status="qisdebug_error", error=_scrub(error, work))
    findings = [
        Finding(
            rule=f["rule"],
            severity=f["severity"],
            line=(f.get("at") or {}).get("line"),
            message=f["message"][:400],
        )
        for f in report.get("findings", [])
    ]
    checks = report.get("coverage", {}).get("checks", {}).values()
    exit_code = report.get("exit_code")
    return Outcome(
        id=program,
        status="script_error" if exit_code else "recorded",
        exit_code=exit_code,
        error=_scrub(
            _raised(report.get("raised")) or (_last_error(stderr) if exit_code else None), work
        ),
        executions=int(report.get("executions") or 0),
        checks_ran=sum(1 for state in checks if not str(state).startswith(("n/a", "skipped"))),
        findings=findings,
    )


def run(data: Path, out: Path, limit: int | None, workers: int) -> None:
    """Run every chosen program not yet in ``OUT/results.jsonl`` and append its outcome."""
    out.mkdir(parents=True, exist_ok=True)
    results = out / "results.jsonl"
    done = set()
    if results.exists():
        done = {Outcome.model_validate_json(line).id for line in results.open()}
    programs = [Program(**p) for p in json.loads(PROGRAMS.read_text(encoding="utf-8"))]
    todo = [p for p in programs if p.id not in done][:limit]
    with ThreadPoolExecutor(workers) as pool, results.open("a", encoding="utf-8") as sink:
        futures = [pool.submit(run_one, data, p, out) for p in todo]
        for count, future in enumerate(as_completed(futures), 1):
            outcome = future.result()
            sink.write(outcome.model_dump_json() + "\n")
            sink.flush()
            if count % 50 == 0:
                print(f"{count}/{len(todo)}", flush=True)


def summary(out: Path) -> None:
    """Print how the programs ended, why they failed, and which checks reported what."""
    outcomes = [Outcome.model_validate_json(line) for line in (out / "results.jsonl").open()]
    print(f"{len(outcomes)} programs")
    print("status:", dict(Counter(o.status for o in outcomes)))
    errors = Counter(
        re.sub(r"'[^']*'", "'…'", o.error or "?")[:90] for o in outcomes if o.status != "recorded"
    )
    print("top errors:")
    for error, count in errors.most_common(25):
        print(f"  {count:5d}  {error}")
    usable = [o for o in outcomes if o.executions and o.checks_ran]
    finished = sum(1 for o in usable if o.status == "recorded")
    print(
        f"ran a circuit, with at least one check run: {len(usable)} "
        f"({finished} finished, {len(usable) - finished} raised later)"
    )
    rules = Counter(f.rule for o in usable for f in o.findings)
    programs = Counter(rule for o in usable for rule in {f.rule for f in o.findings})
    print("findings by rule (findings / programs):")
    for rule, count in sorted(rules.items()):
        print(f"  {rule}: {count} / {programs[rule]}")
    if LABELS.exists():
        _label_summary(usable)


def _label_summary(usable: list[Outcome]) -> None:
    """Print the hand labels by rule, and any finding that has no label."""
    labels = [Label(**item) for item in json.loads(LABELS.read_text(encoding="utf-8"))]
    known = {(item.program, item.rule, item.line): item.label for item in labels}
    tally: dict[str, Counter[str]] = {}
    unlabelled = []
    for outcome in usable:
        for finding in outcome.findings:
            label = known.get((outcome.id, finding.rule, finding.line))
            if label is None:
                unlabelled.append(f"{outcome.id}:{finding.line} {finding.rule}")
            else:
                tally.setdefault(finding.rule, Counter())[label] += 1
    print("hand labels by rule (bug / harmless / wrong):")
    for rule, counts in sorted(tally.items()):
        print(f"  {rule}: {counts['bug']} / {counts['harmless']} / {counts['wrong']}")
    for item in unlabelled:
        print(f"  unlabelled: {item}")


def main() -> None:
    """Parse the command line and run the chosen step."""
    parser = argparse.ArgumentParser(description="Run QisDebug on the LintQ programs.")
    steps = parser.add_subparsers(dest="step", required=True)
    for name in ("select", "run"):
        step = steps.add_parser(name)
        step.add_argument("data", type=Path)
        step.add_argument("out", type=Path)
    steps.choices["run"].add_argument("--limit", type=int)
    steps.choices["run"].add_argument("--workers", type=int, default=6)
    steps.add_parser("summary").add_argument("out", type=Path)
    args = parser.parse_args()
    if args.step == "select":
        select(args.data)
    elif args.step == "run":
        run(args.data, args.out.resolve(), args.limit, args.workers)
    else:
        summary(args.out)


if __name__ == "__main__":
    main()
