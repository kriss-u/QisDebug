"""Find the SDK versions each check works on, and write them as the adapter's bounds.

Run it with the development environment's Python, from anywhere, when a new
SDK version comes out, then commit the bounds file it writes; nothing
re-runs it::

    python bench/compat/probe.py qiskit 2.0.3 2.1.2 2.2.3 2.3.1 2.4.0 2.5.2 2.6.3 --write

For each version it builds a virtual environment with ``uv``, installs this
checkout with that version pinned, and runs the pattern corpus with
``--ignore-bounds``, so every check runs whatever the current bounds say. A
corpus case that fails counts against the rules its pattern expects.

A rule that fails on the oldest versions tested and works from some version
on gets ``since`` that version; one that works until some version and fails
from it on gets ``until`` that version, the first one where it failed. A rule
that fails on versions between working ones is reported for a person to look
at, and its bounds are left as they are. Versions not tested are not
claimed either way, so test the versions the bound should be exact about.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path
from xml.etree import ElementTree

from packaging.version import Version
from pydantic import BaseModel, Field

from qisdebug.core.compat import Bound, Bounds

ROOT = Path(__file__).resolve().parents[2]
CORPUS = ROOT / "bench" / "patterns"
DEFAULT_BOUNDS = ROOT / "src" / "qisdebug" / "qiskit" / "bounds.json"
# Old releases of some dependencies (ibm-platform-services, pulled in by an
# early qiskit-ibm-runtime) build from a setup.py that imports pkg_resources,
# which setuptools 81 removed.
BUILD_CONSTRAINTS = "setuptools<81\n"


class Outcome(BaseModel):
    """What the corpus showed on one SDK version."""

    version: str
    tested: bool
    failing: set[str] = Field(default_factory=set)
    unattributed: list[str] = Field(default_factory=list)
    problem: str = ""


class Want(BaseModel):
    """One finding a corpus script must report; the probe reads only its rule."""

    rule: str


class ScriptSpec(BaseModel):
    """What one corpus script must report."""

    expect: list[Want] = Field(default_factory=list)


class Expected(BaseModel):
    """The part of a pattern's ``expected.json`` the probe reads: the rules each script expects."""

    buggy: ScriptSpec | None = None
    fixed: ScriptSpec | None = None
    script: ScriptSpec | None = None

    def rules(self) -> set[str]:
        """Return every rule any of the pattern's scripts expects."""
        specs = [spec for spec in (self.buggy, self.fixed, self.script) if spec is not None]
        return {want.rule for spec in specs for want in spec.expect}


def _pattern_rules() -> dict[str, set[str]]:
    """Return each corpus pattern's directory name and the rules it expects."""
    return {
        directory.name: Expected.model_validate_json(
            (directory / "expected.json").read_text(encoding="utf-8")
        ).rules()
        for directory in sorted(CORPUS.iterdir())
        if (directory / "expected.json").is_file()
    }


def _run(command: list[str], log: Path) -> bool:
    """Run ``command`` from the repository root, appending its output to ``log``."""
    with log.open("a", encoding="utf-8") as out:
        out.write(f"$ {' '.join(command)}\n")
        out.flush()
        finished = subprocess.run(command, cwd=ROOT, stdout=out, stderr=out, check=False)
        return finished.returncode == 0


def _probe(package: str, version: str, python: str, work: Path) -> Outcome:
    """Install this checkout with ``package==version`` and run the corpus there."""
    env = work / f"{package}-{version}"
    log = work / f"{package}-{version}.log"
    log.write_text("", encoding="utf-8")
    constraints = work / "build-constraints.txt"
    constraints.write_text(BUILD_CONSTRAINTS, encoding="utf-8")
    interpreter = env / "bin" / "python"
    installed = _run(["uv", "venv", "-q", "-p", python, str(env)], log) and _run(
        [
            "uv", "pip", "install", "-q", "--python", str(interpreter),
            "--build-constraints", str(constraints), "-e", ".[dev]", f"{package}=={version}",
        ],
        log,
    )
    if not installed:
        return Outcome(version=version, tested=False, problem=f"install failed, see {log}")
    report = work / f"{package}-{version}.xml"
    _run(
        [
            str(interpreter), "-m", "pytest", "-q", "-n", "auto", "-p", "no:cacheprovider",
            "--ignore-bounds", f"--junitxml={report}", "tests/test_corpus.py",
        ],
        log,
    )
    if not report.is_file():
        return Outcome(version=version, tested=False, problem=f"pytest wrote no report, see {log}")
    return _read_report(version, report, _pattern_rules())


def _read_report(version: str, report: Path, rules: dict[str, set[str]]) -> Outcome:
    """Return the rules whose corpus cases failed in a pytest JUnit report."""
    outcome = Outcome(version=version, tested=True)
    for case in ElementTree.parse(report).getroot().iter("testcase"):
        if case.find("failure") is None and case.find("error") is None:
            continue
        name = case.get("name", "")
        pattern = name[name.find("[") + 1 :].split("-")[0]
        expected = rules.get(pattern, set())
        if expected:
            outcome.failing.update(expected)
        else:
            outcome.unattributed.append(name)
    return outcome


def _bound(
    package: str, rule: str, outcomes: list[Outcome], old: list[Bound]
) -> Bound | str | None:
    """Return the bound the outcomes show for ``rule``, None for none, or why it needs a person."""
    fails = [rule in outcome.failing for outcome in outcomes]
    if not any(fails):
        return None
    if all(fails):
        return "fails on every version tested"
    first_ok = fails.index(False)
    last_ok = len(fails) - 1 - fails[::-1].index(False)
    if any(fails[first_ok : last_ok + 1]):
        return "fails on versions between ones where it works"
    since = outcomes[first_ok].version if first_ok > 0 else None
    until = outcomes[last_ok + 1].version if last_ok + 1 < len(fails) else None
    kept = next((bound.reason for bound in old if bound.package == package), None)
    limits = [f"before {since}" if since else "", f"from {until} on" if until else ""]
    reason = kept or f"its corpus patterns fail on {package} {' and '.join(p for p in limits if p)}"
    return Bound(package=package, since=since, until=until, reason=reason)


def _merge(package: str, bounds: Bounds, outcomes: list[Outcome]) -> tuple[Bounds, list[str]]:
    """Return ``bounds`` with ``package``'s bounds replaced by what the outcomes show."""
    merged = {rule: list(found) for rule, found in bounds.root.items()}
    notes: list[str] = []
    for rule in sorted(set().union(*_pattern_rules().values())):
        old = merged.get(rule, [])
        found = _bound(package, rule, outcomes, old)
        if isinstance(found, str):
            notes.append(f"{rule}: {found}; its bounds are left as they are")
            continue
        others = [bound for bound in old if bound.package != package]
        if found is not None:
            others.append(found)
        if others:
            merged[rule] = others
        else:
            merged.pop(rule, None)
    return Bounds(dict(sorted(merged.items()))), notes


def main() -> int:
    """Probe each version, print the bounds they show and, with ``--write``, save them."""
    parser = argparse.ArgumentParser(
        description="Find the SDK versions each check works on, and write them as bounds."
    )
    parser.add_argument("package", help="the SDK package the bounds are about, such as qiskit")
    parser.add_argument("versions", nargs="+", help="the versions to test")
    parser.add_argument("--python", default="3.12", help="the Python to build environments with")
    parser.add_argument("--bounds", type=Path, default=DEFAULT_BOUNDS, help="the bounds file")
    parser.add_argument("--work", type=Path, default=Path(tempfile.gettempdir()) / "qisdebug-probe")
    parser.add_argument("--write", action="store_true", help="save the bounds file")
    args = parser.parse_args()
    args.work.mkdir(parents=True, exist_ok=True)
    outcomes = []
    for version in sorted(args.versions, key=Version):
        outcome = _probe(args.package, version, args.python, args.work)
        failing = ", ".join(sorted(outcome.failing)) or "nothing"
        shown = f"fails {failing}" if outcome.tested else outcome.problem
        print(f"{args.package} {version}: {shown}")
        for name in outcome.unattributed:
            print(f"  failed with no rule to blame: {name}")
        if outcome.tested:
            outcomes.append(outcome)
    if not outcomes:
        print("no version could be tested")
        return 1
    bounds, notes = _merge(args.package, Bounds.load(args.bounds), outcomes)
    for note in notes:
        print(note)
    text = json.dumps(bounds.model_dump(exclude_none=True), indent=2) + "\n"
    print(text, end="")
    if args.write:
        args.bounds.write_text(text, encoding="utf-8")
        print(f"wrote {args.bounds}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
