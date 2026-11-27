"""Text rendering for the CLI: the verdict printed after a run and by ``qisdebug show``.

Stage 3b adds the detailed views (``--finding``, ``--at``). Output is plain
aligned text; colour arrives with the ``pretty`` extra.
"""

from __future__ import annotations

import shutil
import textwrap
from pathlib import Path

from ..core.model import Finding, Run

TOP = 5


def _location(finding: Finding) -> str:
    return f"{finding.at.file}:{finding.at.line}" if finding.at else "-"


def verdict(run: Run, path: Path, *, top: int = TOP) -> str:
    """Return the run's verdict: counts, the top findings, and every skipped check."""
    analysis = run.manifest.analysis
    if analysis.state == "failed":
        return f"qisdebug: analysis failed: {analysis.error}\nqisdebug: run file -> {path}"
    if analysis.state != "done":
        return f"qisdebug: not analysed yet ({analysis.state}); run: qisdebug show {path}"
    width = shutil.get_terminal_size((100, 20)).columns
    skipped = {rule: s for rule, s in run.coverage.checks.items() if s.startswith("skipped")}
    lines = _headline(run, len(run.coverage.checks) - len(skipped))
    lines.extend(_finding_lines(run, top, width))
    if len(run.findings) > top:
        lines.append(f"... and {len(run.findings) - top} more (qisdebug show {path})")
    for rule, status in sorted(skipped.items()):
        lines.append(_wrap(f"skipped  {rule:<3} ", status.removeprefix("skipped: "), width))
    lines.extend(_coverage_lines(run))
    lines.append(f"run file -> {path}")
    return "\n".join(lines)


def _headline(run: Run, checked: int) -> list[str]:
    problems = sum(1 for f in run.findings if f.severity == "problem")
    warnings = len(run.findings) - problems
    lines = [
        f"qisdebug: {len(run.programs)} circuits recorded, {checked} checks run, "
        f"{problems} problem(s), {warnings} warning(s)"
    ]
    if not run.findings:
        lines.append(
            "qisdebug: nothing could be checked (see skipped checks below)"
            if checked == 0
            else "qisdebug: no problems found by the checks that ran"
        )
    return lines


def _finding_lines(run: Run, top: int, width: int) -> list[str]:
    shown = run.findings[:top]
    location_width = max((len(_location(f)) for f in shown), default=0)
    labels = {"problem": "PROBLEM", "warning": "WARNING"}
    return [
        _wrap(
            f"{labels[f.severity]:<8} {f.rule:<3} {_location(f):<{location_width}}  ",
            f.message,
            width,
        )
        for f in shown
    ]


def _coverage_lines(run: Run) -> list[str]:
    lines = []
    gaps = [name for name, attached in run.coverage.hooks.items() if not attached]
    if gaps:
        lines.append(f"coverage: hook layers not attached: {', '.join(gaps)}")
    if run.coverage.hook_errors:
        count = len(run.coverage.hook_errors)
        lines.append(f"coverage: {count} recording error(s) (qisdebug dump to see them)")
    return lines


def _wrap(prefix: str, text: str, width: int) -> str:
    return textwrap.fill(
        text,
        width=max(width, len(prefix) + 30),
        initial_indent=prefix,
        subsequent_indent=" " * len(prefix),
    )
