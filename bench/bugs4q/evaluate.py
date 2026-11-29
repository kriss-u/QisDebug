"""Run QisDebug on the ported Bugs4Q pairs and print the results table.

Each pair is recorded with ``qisdebug run --json`` and no expectations, so
the table shows what the checks find on their own. A bug counts as caught
when the check named in ``bugs.json`` reports on the buggy script; any
finding on the fixed script is a false positive, unless ``bugs.json``
lists its check in ``fixed_expected`` (a "fixed" version that is not).

Run with ``python bench/bugs4q/evaluate.py`` from the repository root.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

HERE = Path(__file__).resolve().parent


class Bug(BaseModel):
    """One ported bug: how it shows, which check should catch it, and why."""

    id: str
    bugs4q: int
    kind: Literal["silent", "intent"]
    caught_by: str
    note: str
    fixed_expected: list[str] = Field(default_factory=list)


class Manifest(BaseModel):
    """The ported bugs and where they came from."""

    source: str
    source_commit: str
    bugs: list[Bug]


class Outcome(BaseModel):
    """What one recorded script reported: its findings and how many checks ran."""

    findings: list[str]
    checks_ran: int


def record(script: Path, run_dir: Path) -> Outcome:
    """Record ``script`` and return its findings as ``rule:line`` labels."""
    completed = subprocess.run(
        [sys.executable, "-m", "qisdebug.cli", "run", "--json", "--dir", str(run_dir), script.name],
        cwd=script.parent,
        capture_output=True,
        text=True,
        check=False,
    )
    summary = json.loads(completed.stdout)
    findings = [
        f"{f['rule']}:{f['at']['line']}" if f.get("at") else f["rule"] for f in summary["findings"]
    ]
    checks = summary["coverage"]["checks"].values()
    ran = sum(1 for state in checks if not str(state).startswith(("n/a", "skipped")))
    return Outcome(findings=findings, checks_ran=ran)


def verdict(bug: Bug, buggy: Outcome) -> str:
    """Return whether the expected check caught the bug on its own."""
    rules = {label.split(":")[0] for label in buggy.findings}
    if bug.caught_by in rules:
        return "caught"
    if bug.caught_by == "expectation":
        return "needs an expectation"
    return "missed"


def main() -> None:
    """Record every pair and print one table row per bug, then the totals."""
    manifest = Manifest.model_validate_json((HERE / "bugs.json").read_text(encoding="utf-8"))
    print("| Bug | Kind | Expected | Buggy | Fixed | Verdict |")
    print("| --- | --- | --- | --- | --- | --- |")
    false_positives = 0
    with tempfile.TemporaryDirectory(prefix="bugs4q-") as scratch:
        for bug in manifest.bugs:
            outcomes = {
                side: record(HERE / bug.id / f"{side}.py", Path(scratch) / f"{bug.id}-{side}")
                for side in ("buggy", "fixed")
            }
            false_positives += sum(
                1
                for label in outcomes["fixed"].findings
                if label.split(":")[0] not in bug.fixed_expected
            )
            cells = [
                ", ".join(outcomes[side].findings) or f"none ({outcomes[side].checks_ran} ran)"
                for side in ("buggy", "fixed")
            ]
            print(
                f"| {bug.id} | {bug.kind} | {bug.caught_by} | {cells[0]} | {cells[1]} "
                f"| {verdict(bug, outcomes['buggy'])} |"
            )
    print(f"\nfindings on fixed scripts (false positives): {false_positives}")


if __name__ == "__main__":
    main()
