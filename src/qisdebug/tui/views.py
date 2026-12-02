"""The text of each pane, built from ``core.query`` results.

These are plain functions from query models to ``rich`` text, so they can
be tested without a terminal and read the same as the window's panes.
"""

from __future__ import annotations

import io
from pathlib import Path

from rich.console import Console
from rich.style import Style
from rich.table import Table
from rich.text import Text

from ..core.model import GROUP_TITLES, Coverage, Finding, SourceLoc
from ..core.query import FindingDetail, OpView, RunDiff, RunSummary, StateView
from ..core.catalogue import checked, info
from ..core.viewer import CheckRow, Overview, ago_text, when_text

BAR_WIDTH = 20
SEVERITY_STYLE = {"problem": "bold red", "warning": "bold yellow"}


CODE_STYLE = "bold #e6edf3 on #30363d"


def inline(text: str, style: str = "") -> Text:
    """Return ``text`` with its parts between backtick characters drawn as code."""
    out = Text(style=style)
    for number, part in enumerate(text.split("`")):
        if number % 2 and part:
            out.append(part, style=CODE_STYLE)
        else:
            out.append(part)
    return out


def location(at: SourceLoc | None) -> str:
    """Return ``file:line``, or ``-`` when there is no location."""
    return f"{at.file}:{at.line}" if at is not None else "-"


def _short(value: object) -> str:
    """Return ``value`` as text of at most 160 characters."""
    text = value if isinstance(value, str) else repr(value)
    return text if len(text) <= 160 else text[:157] + "…"


def keys_line(owner: str | None) -> Text:
    """Return where the arrow keys go: the cursor, or the list that has the keyboard."""
    if owner is None:
        text = Text("keys: ", style="dim")
        text.append(" cursor ", style="bold black on cyan")
        text.append("  ↑ ↓ line · ← → instruction · Tab: lists", style="dim")
        return text
    text = Text("keys: ", style="dim")
    text.append(f" {owner} list ", style="bold black on yellow")
    text.append("  ↑ ↓ pick · Enter goes there · Tab next tab · Esc cursor", style="dim")
    return text


def header(overview: Overview) -> Text:
    """Return the top bar: the name, the run's script and start time, then its verdict."""
    text = Text()
    text.append("QisDebug  ", style="dim")
    text.append(overview.script or "(no script)", style="bold")
    text.append(f"  {when_text(overview.started)}   ", style="cyan")
    if overview.analysing:
        text.append("analysing…", style="yellow")
    elif overview.analysis.state == "failed":
        text.append(f"analysis failed: {overview.analysis.error or ''}", style="bold red")
    else:
        problems = f"{overview.problems} problem{'' if overview.problems == 1 else 's'}"
        warnings = f"{overview.warnings} warning{'' if overview.warnings == 1 else 's'}"
        text.append(f"{problems}, {warnings}", style="bold red" if overview.problems else "green")
        if overview.ignored:
            text.append(f", {overview.ignored} ignored", style="dim")
    return text


def legend() -> Text:
    """Return the key to the source pane's marks, in the colours the pane uses."""
    text = Text()
    text.append("●", style="cyan")
    text.append(" added gates  ", style="dim")
    text.append("■", style="#c04040")
    text.append(" problem  ", style="dim")
    text.append("■", style="#b08a20")
    text.append(" warning  ", style="dim")
    text.append("▶", style="bold cyan")
    text.append(" cursor", style="dim")
    return text


def group_heading(group: str) -> Text:
    """Return the heading the findings list shows above a group's findings."""
    return Text(GROUP_TITLES[group].upper(), style="bold dim")


def finding_label(finding: Finding) -> Text:
    """Return a finding as its list entry: severity, rule, location, then the message."""
    text = Text()
    text.append(finding.severity.upper(), style=SEVERITY_STYLE.get(finding.severity, "bold"))
    text.append(f"  {finding.rule}  ", style="bold")
    text.append(location(finding.at), style="cyan")
    text.append("\n")
    text.append_text(inline(finding.title or finding.rule, "bold"))
    text.append("\n")
    text.append_text(inline(finding.message))
    return text


def no_findings(overview: Overview) -> str:
    """Return what the findings pane says when it has nothing to list."""
    if overview.analysing:
        return "Running the checks…"
    if any(checked(status) for status in overview.coverage.checks.values()):
        return "No problems found by the checks that ran. Coverage lists every check and why."
    return "Nothing could be checked; see Coverage for why."


def state_text(view: StateView) -> str:
    """Return the state pane's table as plain text, as it is drawn."""
    console = Console(width=120, no_color=True, record=True, file=io.StringIO())
    console.print(state(view))
    return console.export_text()


def copy_link(target: str) -> Text:
    """Return a clickable "⧉ copy" that copies ``target`` (a pane's contents) to the clipboard."""
    action = {"@click": f"app.copy_pane('{target}')"}
    return Text("⧉ copy", style=Style(color="cyan", meta=action))


def finding_detail(detail: FindingDetail) -> Text:
    """Return a finding's evidence, next step and related locations."""
    finding = detail.finding
    text = Text()
    text.append(f"{finding.id}  ", style="bold")
    text.append(f"{GROUP_TITLES[finding.group]}\n", style="dim")
    text.append_text(inline(info(finding.rule).summary, "dim"))
    text.append("\n\n")
    for key, value in finding.evidence.items():
        if value is None or value == []:
            continue
        text.append(f"{key}: ", style="dim")
        text.append(f"{_short(value)}\n")
    if finding.next_step:
        text.append("\n")
        text.append_text(inline(finding.next_step, "italic"))
        text.append("\n")
    if finding.related:
        text.append("\nRelated: ", style="dim")
        text.append(", ".join(location(r) for r in finding.related), style="cyan")
        text.append("\n")
    if detail.call_path:
        text.append("Called from: ", style="dim")
        text.append(" ← ".join(detail.call_path) + "\n")
    return text


STATUS_MEANINGS = {
    "ok": "It examined everything of its kind in the run and none had the problem.",
    "problem": "It found a problem; the finding is listed under Findings.",
    "warning": "It found something that is probably a mistake; see Findings.",
    "n/a": "The run had nothing of this kind, so there was nothing to check. That is not a pass.",
    "skipped": "The run had something of this kind, but it could not be checked (the reason is "
    "given). That is not a pass.",
}


def check_explanation(row: CheckRow) -> Text:
    """Return what a check looks for, its status, and what that status means."""
    text = Text()
    text.append(f"{row.rule}  ", style="bold")
    text.append_text(inline(row.title, "bold"))
    text.append("\n")
    text.append_text(inline(row.summary))
    text.append("\n\n")
    text.append("Status: ", style="dim")
    text.append_text(inline(row.status))
    text.append("\n")
    meaning = STATUS_MEANINGS.get(row.status.split(":")[0].split(" ")[0], "")
    if meaning:
        text.append(f"{meaning}\n", style="dim")
    if row.places:
        text.append(
            f"\nEnter lists the {len(row.places)} line(s) it examined; Enter on one shows it.",
            style="dim",
        )
    return text


def coverage_gaps(cover: Coverage) -> Text:
    """Return how to use the Coverage tab, then hook layers not attached and recording errors."""
    text = Text(
        "Every check, by group. Highlight one to see what it looks for; Enter lists the "
        "lines it examined.\n",
        style="dim",
    )
    if not cover.checks:
        text.append("No checks have run yet.\n", style="dim")
    gaps = [name for name, attached in cover.hooks.items() if not attached]
    if gaps:
        text.append(f"\nHook layers not attached: {', '.join(gaps)}\n", style="yellow")
    if cover.missing_targets:
        text.append(f"Missing patch targets: {', '.join(cover.missing_targets)}\n", style="yellow")
    if cover.hook_errors:
        text.append("\nRecording errors\n", style="bold")
        for error in cover.hook_errors:
            text.append(f"{error.hook}: ", style="bold")
            text.append(f"{error.message}\n")
    return text


def _plural(number: int, word: str) -> str:
    """Return ``1 problem`` or ``2 problems``."""
    return f"{number} {word}{'' if number == 1 else 's'}"


def runs_hint(baseline: str | None) -> Text:
    """Return the runs tab's hint: its keys, and which baseline findings compare with."""
    text = Text("Highlight a run: Enter opens it, c compares, b makes it the baseline (E2).")
    if baseline:
        text.append("\nFindings compare with the baseline ")
        text.append(Path(baseline).name, style=CODE_STYLE)
        text.append(".")
    return text


def run_label(summary: RunSummary, current: bool, baseline: bool = False) -> Text:
    """Return a run as its list entry, marked when it is the open run or the baseline."""
    text = Text()
    text.append(summary.script or "(no script)", style="bold")
    if current:
        text.append("  open", style="bold cyan")
    if baseline:
        text.append("  baseline", style="bold")
    text.append(f"  {ago_text(summary.started)}", style="dim")
    text.append(f"\n{when_text(summary.started)}  ", style="cyan")
    if summary.analysis != "done":
        text.append(summary.analysis, style="dim")
    elif not summary.problems and not summary.warnings:
        text.append("no findings", style="green")
    else:
        if summary.problems:
            text.append(f"{_plural(summary.problems, 'problem')} ", style="red")
        if summary.warnings:
            text.append(_plural(summary.warnings, "warning"), style="yellow")
    if summary.analysis == "done" and summary.ignored:
        text.append(f"  {summary.ignored} ignored", style="dim")
    return text


def comparison(diff: RunDiff, started_a: float, other: tuple[str | None, float]) -> Text:
    """Return how two runs differ: which runs (``other`` is its script and start time), then
    per circuit, then the findings gone and new."""
    script_b, started_b = other
    text = Text()
    text.append("Comparing ", style="dim")
    text.append("this run ", style="bold")
    text.append(when_text(started_a), style="cyan")
    text.append("  →  ", style="dim")
    text.append(f"{script_b or 'other run'} ", style="bold")
    text.append(f"{when_text(started_b)}\n\n", style="cyan")
    if not diff.programs:
        text.append("No differences in the executed circuits.\n", style="dim")
    for entry in diff.programs:
        text.append(
            f"{entry.name or entry.program_a}: size {entry.size_delta:+d}, "
            f"depth {entry.depth_delta:+d}\n"
        )
        if entry.first_divergent_op is not None:
            before = f"{entry.op_a.name} at {entry.at_a}" if entry.op_a else "(nothing)"
            after = f"{entry.op_b.name} at {entry.at_b}" if entry.op_b else "(nothing)"
            text.append(f"  first different op {entry.first_divergent_op}: {before} → {after}\n")
        if entry.counts_total_variation is not None:
            text.append(
                f"  counts total variation {entry.counts_total_variation:.4f}\n", style="dim"
            )
    for key in diff.findings_only_in_a:
        text.append(f"Finding gone: {key}\n", style="green")
    for key in diff.findings_only_in_b:
        text.append(f"New finding: {key}\n", style="red")
    return text


def _qubit_order(num_qubits: int) -> str:
    """Return the qubit order of a basis label, as the window's axis shows it."""
    labels = [f"q{num_qubits - 1 - i}" for i in range(num_qubits)]
    return f"|{labels[0]} … q0⟩" if num_qubits > 6 else f"|{' '.join(labels)}⟩"


def state(view: StateView | None) -> Table | Text:
    """Return the state after the cursor: top amplitudes as bars, then each qubit's P(1)."""
    if view is None:
        return Text("Computing the state…", style="dim")
    if view.skipped:
        return Text(f"State not computed: {view.skipped}", style="dim")
    table = Table(box=None, pad_edge=False, show_edge=False, expand=False)
    table.add_column(_qubit_order(view.num_qubits or 0), style="bold")
    table.add_column("probability", no_wrap=True)
    table.add_column("amplitude", justify="right", style="dim")
    for amplitude in view.top:
        filled = round(amplitude.probability * BAR_WIDTH)
        probability = Text("█" * filled, style="cyan")
        probability.append("·" * (BAR_WIDTH - filled), style="dim")
        probability.append(f" {amplitude.probability:.3f}")
        table.add_row(
            f"|{amplitude.basis}⟩",
            probability,
            f"{amplitude.magnitude:.3f} ∠ {amplitude.phase / 3.141592653589793:+.2f}π",
        )
    if view.bloch:
        table.add_row("", "", "")
        for qubit, (x, y, z) in enumerate(view.bloch):
            length = (x * x + y * y + z * z) ** 0.5
            note = "" if length > 0.99 else "  entangled or mixed"
            table.add_row(f"q{qubit}", f"P(1) = {(1 - z) / 2:.3f}", f"|r| = {length:.2f}{note}")
    return table


def status(name: str, upto: int, ops: list[OpView], line: str | None = None) -> str:
    """Return the status line: where the cursor is, and the instruction or finding line there."""
    current = ops[upto - 1] if upto > 0 else None
    tail = ""
    if current is not None:
        where = f"at {current.at}" if current.at else "(made by the transpiler)"
        tail = f" · last: {current.name} {where}"
    if line is not None:
        tail = f" · at {line}, which added nothing to this circuit"
    return f"{name}: after {upto} of {len(ops)} instructions{tail}"
