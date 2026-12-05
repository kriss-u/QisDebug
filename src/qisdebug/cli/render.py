"""Text rendering for the CLI.

Each function renders one :mod:`qisdebug.core.query` result: the verdict
printed after a run and by ``qisdebug show``, one finding in full
(``--finding``), what a line added (``--at``), an expectation report
(``check``), the run list (``runs``) and a run comparison (``diff``).

Renderers return plain aligned text, which is what pipes, files and tests
see. :func:`emit` adds colour on top when the stream is a terminal, the
``pretty`` extra (``rich``) is installed and ``NO_COLOR`` is not set.
"""

from __future__ import annotations

import importlib.util
import os
import shutil
import sys
import textwrap
import time
from pathlib import Path
from typing import TextIO

from ..core.catalogue import checked, info
from ..core.comparison import ComparisonSummary
from ..core.checks.expectations import ExpectationReport
from ..core.model import GROUP_TITLES, Finding, Run
from ..core.query import (
    FindingDetail,
    OpsAt,
    OpView,
    RunDiff,
    RunSummary,
    SourceExcerpt,
    StateView,
)

TOP = 5
COLOURS = (
    (r"\bPROBLEM\b|\bFAIL\b|new finding:", "bold red"),
    (r"\bWARNING\b", "bold yellow"),
    (r"\bPASS\b|finding gone:", "bold green"),
    (r"(?m)^skipped .*$|\bSKIPPED\b", "dim"),
    (r"(?m)^\s*>.*$", "bold"),
    (r"[\w./\\-]+\.py:\d+(#\d+)?", "cyan"),
    (r"\b[A-Z]\d+-\d+\b", "magenta"),
    (r"(?m)^(?:Circuit structure|What ran|Reading results|Your expectations)$", "bold"),
)


def _colour(stream: TextIO) -> bool:
    return (
        stream.isatty()
        and "NO_COLOR" not in os.environ
        and importlib.util.find_spec("rich") is not None
    )


def emit(text: str, stream: TextIO | None = None) -> None:
    """Print rendered ``text`` to ``stream`` (stdout by default), coloured on a terminal."""
    out = stream if stream is not None else sys.stdout
    if not _colour(out):
        print(text, file=out)
        return
    from rich.console import Console
    from rich.text import Text

    styled = Text(text)
    for pattern, style in COLOURS:
        styled.highlight_regex(pattern, style)
    Console(file=out, highlight=False, soft_wrap=True).print(styled)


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
    ran = sum(checked(s) for s in run.coverage.checks.values())
    lines = _headline(run, ran)
    lines.extend(_finding_lines(run, top, width))
    if len(run.findings) > top:
        lines.append(f"... and {len(run.findings) - top} more (qisdebug show {path})")
    for rule, status in sorted(skipped.items()):
        reason = f"{info(rule).title}: {status.removeprefix('skipped: ')}"
        lines.append(_wrap(f"skipped  {rule:<3} ", reason, width))
    if ran == 0 and not run.findings:
        for rule, status in sorted(run.coverage.checks.items()):
            if status.startswith("n/a"):
                reason = f"{info(rule).title}: {status.removeprefix('n/a: ')}"
                lines.append(_wrap(f"n/a      {rule:<3} ", reason, width))
    lines.extend(_coverage_lines(run))
    lines.append(f"run file -> {path}")
    return "\n".join(lines)


def _headline(run: Run, ran: int) -> list[str]:
    problems = sum(1 for f in run.findings if f.severity == "problem")
    warnings = len(run.findings) - problems
    ignored = f", {len(run.ignored)} ignored by a comment" if run.ignored else ""
    lines = [
        f"qisdebug: {len(run.programs)} circuits recorded, {ran} checks run, "
        f"{problems} problem(s), {warnings} warning(s){ignored}"
    ]
    raised = run.manifest.raised
    if raised is not None:
        lines.append(f"qisdebug: {raised.describe()}")
    if not run.findings:
        lines.append(
            "qisdebug: nothing could be checked (each check's reason is below)"
            if ran == 0
            else "qisdebug: no problems found by the checks that ran"
        )
    return lines


def _finding_lines(run: Run, top: int, width: int) -> list[str]:
    """Return the first ``top`` findings, under a heading for each group they fall in."""
    shown = run.findings[:top]
    location_width = max((len(_location(f)) for f in shown), default=0)
    labels = {"problem": "PROBLEM", "warning": "WARNING"}
    lines: list[str] = []
    group = None
    for f in shown:
        if f.group != group:
            group = f.group
            lines.append(GROUP_TITLES[group])
        lines.append(
            _wrap(
                f"{labels[f.severity]:<8} {f.rule:<3} {_location(f):<{location_width}}  ",
                f.message,
                width,
            )
        )
    return lines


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


def _op_line(op: OpView, marked: bool = False) -> str:
    wires = ", ".join(f"q{q}" for q in op.qubits)
    if op.clbits:
        wires += " -> " + ", ".join(f"c{c}" for c in op.clbits)
    params = ""
    if op.params:
        params = "(" + ", ".join(p if isinstance(p, str) else f"{p:.4g}" for p in op.params) + ")"
    mark = ">" if marked else " "
    return f"  {mark}{op.index:>5}  {op.name}{params} {wires}".rstrip() + (
        f"    {op.at}" if op.at else ""
    )


def _source_lines(excerpt: SourceExcerpt) -> list[str]:
    if excerpt.missing:
        return [f"  (source {excerpt.file} is not readable now)"]
    lines = [f"  {excerpt.file}:"]
    if excerpt.changed_since_run:
        lines.append("  (the file has changed since the run was recorded)")
    lines.extend(
        f"  {'>' if line.marked else ' '}{line.number:>5}  {line.text}" for line in excerpt.lines
    )
    return lines


def _state_lines(view: StateView) -> list[str]:
    if view.skipped:
        return [f"  state: skipped: {view.skipped}"]
    lines = [f"  state after op {view.upto_op - 1} ({view.bit_order}):"]
    for amplitude in view.top:
        lines.append(
            f"    |{amplitude.basis}⟩  p={amplitude.probability:.4f}  "
            f"|a|={amplitude.magnitude:.4f}  phase={amplitude.phase:+.4f}"
        )
    if view.p1:
        marginals = ", ".join(f"q{i}={p:.3f}" for i, p in enumerate(view.p1))
        lines.append(f"  P(1) per qubit: {marginals}")
    return lines


def finding_detail(detail: FindingDetail) -> str:
    """Return one finding with evidence, source, call path, circuit and state."""
    finding = detail.finding
    lines = [
        f"{finding.id}  {finding.severity.upper()}  {finding.rule} "
        f"({GROUP_TITLES[finding.group]})  {_location(finding)}",
        f"  {finding.message}",
        f"  check: {finding.rule} {info(finding.rule).title}: {info(finding.rule).summary}",
    ]
    if finding.evidence:
        lines.append("  evidence:")
        lines.extend(f"    {key}: {value}" for key, value in finding.evidence.items())
    if finding.next_step:
        lines.append(f"  next step: {finding.next_step}")
    if detail.source is not None:
        lines.extend(_source_lines(detail.source))
    if detail.call_path:
        lines.append("  related: " + ", ".join(detail.call_path))
    if detail.circuit:
        target = finding.target
        lines.append(f"  circuit {target.program if target else ''}:")
        start = target.op_start if target and target.op_start is not None else -1
        end = target.op_end if target and target.op_end is not None else -1
        lines.extend(_op_line(op, start <= op.index <= end) for op in detail.circuit)
    if detail.state is not None:
        lines.extend(_state_lines(detail.state))
    return "\n".join(lines)


def comparison_summary(compared: ComparisonSummary) -> str:
    """Return each side's gate, outcomes and state in brief."""
    head = f"  compared: {compared.before.title} vs {compared.after.title}"
    if compared.distance is not None:
        head += f"; outcomes differ by {compared.distance:.3f} (total variation)"
    lines = [head]
    if compared.fidelity is not None:
        lines.append(f"  states where they part: fidelity {compared.fidelity:.4f}")
    elif compared.note:
        lines.append(f"  states: {compared.note}")
    for side in (compared.before, compared.after):
        lines.append(f"  {side.title}: circuit {side.program}, {side.length} instructions")
        if side.op is not None:
            lines.append(f"    the finding's gate: {_op_line(side.op).strip()}")
        if side.outcomes_skipped:
            lines.append(f"    outcomes: skipped: {side.outcomes_skipped}")
        else:
            shown = ", ".join(f"{key} {p:.4f}" for key, p in side.outcomes)
            label = "Expected outcomes"
            if side.shots is not None:
                backend = f" on {side.backend}" if side.backend else ""
                label = f"Recorded outcomes ({side.shots:,} shots{backend})"
            lines.append(f"    {label}: {shown}")
        lines.extend(f"  {line}" for line in _state_lines(side.state))
    return "\n".join(lines)


def ops_at(view: OpsAt) -> str:
    """Return what a source line added, each time it ran, and the state after the chosen hit."""
    lines = [f"{view.at}: added instructions {len(view.hits)} time(s)"]
    for hit in view.hits:
        mark = "*" if view.chosen is not None and hit == view.chosen else " "
        circuit = hit.program_name or hit.program
        lines.append(
            f"  {mark} #{hit.iteration}  circuit {circuit} ops {hit.op_start}-{hit.op_end}"
        )
    if view.chosen is not None:
        lines.append("  circuit around the chosen hit:")
        lines.extend(
            _op_line(op, view.chosen.op_start <= op.index <= view.chosen.op_end)
            for op in view.circuit
        )
    if view.state is not None:
        lines.extend(_state_lines(view.state))
    return "\n".join(lines)


def expectation_report(report: ExpectationReport) -> str:
    """Return each expectation's result and the first failing point."""
    lines = []
    for result in report.results:
        measure = ""
        if result.fidelity is not None:
            measure = f"fidelity {result.fidelity:.4f}"
        elif result.total_variation is not None:
            measure = f"total variation {result.total_variation:.4f}"
        elif result.max_difference is not None:
            measure = f"max difference {result.max_difference:.4f}"
        label = f" ({result.label})" if result.label else ""
        reason = f"  {result.reason}" if result.reason else ""
        lines.append(f"{result.status.upper():<8} {result.at}{label}  {measure}{reason}".rstrip())
        lines.extend(
            f"           {key}: expected {e:.4f}, got {a:.4f}"
            for key, e, a in result.largest_differences[:3]
        )
    lines.append(
        f"{report.passed} passed, {report.failed} failed, {report.skipped} skipped; "
        + (f"first failing: {report.first_failing}" if report.first_failing else "none failed")
    )
    return "\n".join(lines)


def run_list(summaries: list[RunSummary]) -> str:
    """Return one line per run, newest first."""
    if not summaries:
        return "no runs recorded"
    lines = []
    for summary in summaries:
        when = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(summary.started))
        verdict_text = (
            f"{summary.problems} problem(s), {summary.warnings} warning(s)"
            + (f", {summary.ignored} ignored" if summary.ignored else "")
            if summary.analysis == "done"
            else summary.analysis
        )
        lines.append(f"{summary.id}  {when}  {summary.script or '-'}  {verdict_text}")
    return "\n".join(lines)


def run_diff(diff: RunDiff) -> str:
    """Return how two runs differ, circuit by circuit."""
    lines = [f"comparing {diff.run_a} -> {diff.run_b}"]
    if not diff.programs and not diff.only_in_a and not diff.only_in_b:
        lines.append(
            "  no differences in the compared circuits" if diff.compared_circuits
            else "  no recorded circuits to compare"
        )
    for entry in diff.programs:
        lines.append(
            f"  circuit {entry.name or entry.program_a} (matched by {entry.matched_by}): "
            f"size {entry.size_delta:+d}, depth {entry.depth_delta:+d}"
        )
        if entry.first_divergent_op is not None:
            left = f"{entry.op_a.name} at {entry.at_a}" if entry.op_a else "(nothing)"
            right = f"{entry.op_b.name} at {entry.at_b}" if entry.op_b else "(nothing)"
            lines.append(f"    first different op {entry.first_divergent_op}: {left} -> {right}")
        if entry.counts_total_variation is not None:
            lines.append(f"    counts total variation: {entry.counts_total_variation:.4f}")
            lines.extend(
                f"      {bits}: {a:.2%} -> {b:.2%}" for bits, a, b in entry.outcome_deltas
            )
    for name in diff.only_in_a:
        lines.append(f"  only in {diff.run_a}: {name}")
    for name in diff.only_in_b:
        lines.append(f"  only in {diff.run_b}: {name}")
    for key in diff.findings_only_in_a:
        lines.append(f"  finding gone: {key}")
    for key in diff.findings_only_in_b:
        lines.append(f"  new finding: {key}")
    return "\n".join(lines)
