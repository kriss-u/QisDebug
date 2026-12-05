"""The text of each pane, built from ``core.query`` results.

These are plain functions from query models to ``rich`` text, so they can
be tested without a terminal and read the same as the window's panes.
"""

from __future__ import annotations

import io
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from rich.cells import cell_len, set_cell_size
from rich.console import Console, ConsoleOptions, RenderableType
from rich.style import Style
from rich.table import Table
from rich.text import Text

from ..core import measurements
from ..core.model import GROUP_TITLES, Coverage, Finding, Program, SourceLoc
from ..core.query import FindingDetail, OpView, RunDiff, RunSummary, StateView
from ..core.states import StateSummary, remaining_text
from ..core.catalogue import checked, info
from ..core.viewer import CheckRow, Overview, ago_text, when_text
from .notation import indexed_name, phase_label, qubit_labels
from .source import SOURCE_MARKERS

BAR_WIDTH = 20
STATE_BAR_COLOR = "#397bd8"
MEASUREMENT_BAR_COLOR = "#008978"
REMAINING_BAR_COLOR = "#9062c9"
SEVERITY_STYLE = {"problem": "bold red", "warning": "bold yellow"}
SOURCE_LINK_STYLE = Style(underline=True)


CODE_STYLE = "magenta not bold"
QUBIT_STYLE = "cyan not bold"
INLINE_TOKENS = re.compile(
    r"`(?P<code>[^`]+)`|(?P<ket>\|[01+−\-…]+[>⟩〉〉])|"
    r"\b[Qq]ubits?\s+(?P<qubits>\d+(?:(?:,\s*(?:and\s+)?|\s+and\s+)\d+)*)|"
    r"(?P<api>\b(?:(?:Ancilla|Classical|Quantum)Register|QuantumCircuit|DensityMatrix|"
    r"(?:Aer|Basic|Statevector)Simulator|Statevector(?:Estimator|Sampler)|"
    r"(?:Backend)?(?:Estimator|Sampler)V\d+)\b(?:\.[A-Za-z_]\w*)*|"
    r"\b[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*\(\))"
)


def _qubit(index: int, labels: Sequence[str]) -> str:
    return labels[index] if 0 <= index < len(labels) else f"q{index}"


def inline(
    text: str, style: str | Style = "", labels: Sequence[str] = (), *,
    links: dict[str, Text] | None = None,
) -> Text:
    """Format SDK identifiers, basis states, qubit references and known source links."""
    tokens = INLINE_TOKENS
    if links:
        names = "|".join(map(re.escape, links))
        tokens = re.compile(rf"(?P<source>(?<![\w./\\])(?:{names})\b)|{INLINE_TOKENS.pattern}")
    out = Text(style=style)
    end = 0
    for match in tokens.finditer(text):
        out.append(text[end:match.start()])
        if match.lastgroup == "source" and links is not None:
            out.append_text(links[match[0]])
        elif match.lastgroup == "qubits":
            for part in re.split(r"(\d+)", match["qubits"]):
                if part.isdigit():
                    out.append(_qubit(int(part), labels), style=QUBIT_STYLE)
                else:
                    out.append(part)
        else:
            value = match[match.lastgroup or 0]
            value = re.sub(r"\|([01+−\-…]+)[>〉〉]", r"|\1⟩", value)
            out.append(value, style=CODE_STYLE)
        end = match.end()
    out.append(text[end:])
    return out


def source_label(file: str, line: int, show_file: bool) -> str:
    """Label a source location with the filename when it distinguishes files."""
    return f"line {line} in {Path(file).name}" if show_file else f"line {line}"


def _source_link(at: SourceLoc, label: str) -> Text:
    action = {"@click": f"app.go_to_source({at.file!r}, {at.line})"}
    return Text(label, style=SOURCE_LINK_STYLE + Style(meta=action))


def jump_link(at: SourceLoc, show_file: bool) -> Text:
    """Return a clickable action to show a related source line."""
    return _source_link(at, f"Go to {source_label(at.file, at.line, show_file)}")


def _finding_links(finding: Finding, show_file: bool) -> dict[str, Text]:
    """Match references in the prose to the finding's recorded source locations."""
    links: dict[str, Text] = {}
    for at in [finding.at, *finding.related]:
        if at is None:
            continue
        local = finding.at is not None and at.file == finding.at.file
        line = f"line {at.line}"
        qualified = f"{Path(at.file).name}, {line}"
        link = _source_link(at, qualified if show_file or not local else line)
        links[f"{at.file}:{at.line}"] = link
        links[f"{at.file}, {line}"] = link
        if local:
            links[line] = _source_link(at, line)
            links[line.capitalize()] = _source_link(at, line.capitalize())
    return links


def rerun_prompt() -> Text:
    """Offer an updated recording when the code on disk changes."""
    action = Style(color="cyan", underline=True, meta={"@click": "app.rerun"})
    return Text.assemble("Source changed since this run.  ", ("Rerun script [r]", action))


def rule_key(rule: str) -> tuple[str, int, str]:
    """Sort numbered check IDs in numeric order within their letter prefix."""
    match = re.fullmatch(r"([A-Za-z]+)(\d+)(.*)", rule)
    return (match[1], int(match[2]), match[3]) if match else (rule, 0, "")


def order_findings(findings: list[Finding]) -> list[Finding]:
    """Group findings and order each severity by check number."""
    groups = {group: index for index, group in enumerate(dict.fromkeys(f.group for f in findings))}
    return sorted(
        findings, key=lambda f: (groups[f.group], f.severity != "problem", rule_key(f.rule))
    )


def finding_qubits(finding: Finding, programs: Sequence[Program]) -> list[str]:
    """Get labels for references to one unambiguous circuit."""
    target = finding.target
    if target is None or target.compared_with is not None:
        return []
    program = next((p for p in programs if p.id == target.program), None)
    return qubit_labels(program.num_qubits, program.qregs) if program else []


def _short(value: object) -> str:
    """Return ``value`` as text of at most 160 characters."""
    text = value if isinstance(value, str) else repr(value)
    return text if len(text) <= 160 else text[:157] + "…"


def header(overview: Overview) -> Text:
    """Return the run's script, start time and verdict."""
    text = Text()
    text.append(overview.script or "(no script)", style="bold")
    text.append(f"  {when_text(overview.started)}   ", style="cyan")
    if overview.analysing:
        text.append("analysing…", style="yellow")
    elif overview.analysis.state == "failed":
        text.append(f"analysis failed: {overview.analysis.error or ''}", style="bold red")
    else:
        if overview.problems:
            text.append(_plural(overview.problems, "problem"), style=SEVERITY_STYLE["problem"])
        if overview.warnings:
            if overview.problems:
                text.append(", ")
            text.append(_plural(overview.warnings, "warning"), style=SEVERITY_STYLE["warning"])
        if not overview.problems and not overview.warnings:
            text.append("No findings", style="green")
        if overview.ignored:
            text.append(f", {overview.ignored} ignored", style="dim")
    return text


def legend() -> Text:
    """Return the key to the source pane's marks, in the colours the pane uses."""
    return Text("  ").join(
        Text.assemble((icon, style), (f" {label}", "dim"))
        for icon, label, style in SOURCE_MARKERS.values()
    )


def group_heading(group: str) -> Text:
    """Return the heading above a group of findings or checks."""
    return Text(GROUP_TITLES[group].upper(), style="bold")


def finding_label(finding: Finding, labels: Sequence[str] = (), show_file: bool = False) -> Text:
    """Return a finding as its list entry: severity, rule, location, then the message."""
    text = Text()
    text.append(finding.severity.capitalize(), style=SEVERITY_STYLE.get(finding.severity, "bold"))
    text.append(f"  {finding.rule}", style="bold")
    if finding.at:
        label = source_label(finding.at.file, finding.at.line, show_file)
        text.append("  " + label[0].upper() + label[1:], style="cyan")
    text.append("\n")
    text.append_text(inline(finding.title or finding.rule, labels=labels))
    text.append("\n")
    text.append_text(
        inline(finding.message, labels=labels, links=_finding_links(finding, show_file))
    )
    return text


def no_findings(overview: Overview) -> str:
    """Return what the findings pane says when it has nothing to list."""
    if overview.analysing:
        return "Running the checks…"
    if any(checked(status) for status in overview.coverage.checks.values()):
        return "No problems found by the checks that ran. Coverage lists every check and why."
    return "Nothing could be checked; see Coverage for why."


def state_text(view: StateView, program: Program | None = None) -> str:
    """Copy the state with full basis labels and qubit order."""
    if view.measurements:
        recorded = measurements.as_text(view.measurements, view.upto_op)
        return recorded + remaining_text(view.remaining)
    output = state(view, program)
    width = 120
    if isinstance(output, _StateOutput):
        output.abbreviate = False
        width = max(width, cell_len(" ".join(output.labels)) + 48)
    console = Console(width=width, no_color=True, record=True, file=io.StringIO())
    console.print(output)
    return console.export_text()


def finding_detail(
    detail: FindingDetail, labels: Sequence[str] = (), show_file: bool = False
) -> Text:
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
        text.append(f"{key.replace('_', ' ')}: ", style="dim")
        if (
            key in {"ancilla", "partner", "qubit"}
            and isinstance(value, int)
            and not isinstance(value, bool)
        ):
            text.append(_qubit(value, labels), style=QUBIT_STYLE)
        else:
            text.append_text(inline(_short(value), labels=labels))
        text.append("\n")
    if finding.next_step:
        text.append("\n")
        text.append_text(
            inline(finding.next_step, labels=labels, links=_finding_links(finding, show_file))
        )
        text.append("\n")
    if finding.related:
        text.append("\nRelated lines\n", style="dim")
        for at in finding.related:
            text.append_text(jump_link(at, show_file))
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
    text = Text("Enter opens, c compares, b sets the baseline. Space selects, Ctrl+A selects all. "
                "Backspace moves selected runs to trash.")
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
        text.append("  Currently open", style="bold cyan")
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
    if not (diff.programs or diff.only_in_a or diff.only_in_b):
        summary = "No differences in the compared circuits." if diff.compared_circuits else (
            "No recorded circuits to compare."
        )
        text.append(f"{summary}\n", style="dim")
    for name in diff.only_in_a:
        text.append(f"Only in this run: {name}\n")
    for name in diff.only_in_b:
        text.append(f"Only in the other run: {name}\n")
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
                f"  Outcome distance {entry.counts_total_variation:.1%}\n", style="dim"
            )
            for bits, before, after in entry.outcome_deltas:
                text.append(f"    {bits}  {before:.1%} → {after:.1%}\n")
    for key in diff.findings_only_in_a:
        text.append(f"Finding gone: {key}\n", style="green")
    for key in diff.findings_only_in_b:
        text.append(f"New finding: {key}\n", style="red")
    return text


def _middle(text: str, width: int) -> str:
    """Fit text by keeping its beginning and end on either side of an ellipsis."""
    if cell_len(text) <= width:
        return text
    if width < 3:
        return "…" if width else ""
    left = width // 2
    start = set_cell_size(text, left).rstrip()
    end = set_cell_size(text[::-1], width - left - 1)[::-1].lstrip()
    return f"{start}…{end}"


def _edge_labels(labels: Iterable[str], width: int) -> list[str]:
    """Take complete qubit names from one end of the basis order."""
    shown: list[str] = []
    for label in labels:
        width -= cell_len(label) + bool(shown)
        if width < 0:
            break
        shown.append(label)
    return shown


def _qubit_order(labels: list[str], width: int | None) -> str:
    """Keep as many whole names as fit at both ends of the basis order."""
    order = labels[::-1]
    full = " ".join(order)
    if width is None or cell_len(full) + 2 <= width:
        return f"|{full}⟩"
    room = max(width - 5, 0)
    left = _edge_labels(order, (room + 1) // 2)
    right = _edge_labels(reversed(order), room - cell_len(" ".join(left)))
    if left and right:
        return f"|{' '.join(left)} … {' '.join(reversed(right))}⟩"
    return f"|{_middle(full, max(width - 2, 0))}⟩"


def probability_bar(probability: float, width: int, color: str) -> Text:
    """Draw a probability bar in the color of its distribution."""
    filled = round(probability * width)
    out = Text("█" * filled, style=color)
    out.append("░" * (width - filled), style="dim")
    return out


def _probability(probability: float, width: int, color: str) -> Text:
    out = probability_bar(probability, width, color)
    out.append(f" {probability:.3f}" if width else f"{probability:.3f}")
    return out


def _amplitudes(view: StateSummary, width: int, abbreviate: bool, bar_color: str) -> Table:
    values = [f"{a.magnitude:.3f} ∠ {phase_label(a.phase)}" for a in view.top]
    value_width = max(9, max(map(len, values), default=0))
    basis_size = max(5, max((len(a.basis) + 2 for a in view.top), default=0))
    table = Table(box=None, pad_edge=False, expand=False)
    table.add_column("basis", style="bold", no_wrap=True)
    if width < value_width + min(basis_size, 9) + 15:
        heading = "Pr / amplitude"
        table.add_column(heading)
        room = width - max(value_width, len(heading)) - 2
        for amplitude, value in zip(view.top, values):
            basis = _middle(amplitude.basis, max(room - 2, 1))
            table.add_row(f"|{basis}⟩", Text(f"{amplitude.probability:.3f}\n{value}"))
        return table
    reserved = min(basis_size, max(9, width // 3)) if abbreviate else basis_size
    bars = min(BAR_WIDTH, max(width - reserved - value_width - 10, 0))
    room = width - value_width - max(11, bars + 6) - 4
    table.add_column("probability", no_wrap=True)
    table.add_column("amplitude", justify="right", style="dim", no_wrap=True)
    for amplitude, value in zip(view.top, values):
        basis = _middle(amplitude.basis, max(room - 2, 1)) if abbreviate else amplitude.basis
        table.add_row(f"|{basis}⟩", _probability(amplitude.probability, bars, bar_color), value)
    return table


def _marginals(view: StateSummary, labels: list[str]) -> Table:
    table = Table(box=None, pad_edge=False)
    table.add_column("qubit", style="bold")
    table.add_column("P(1)", no_wrap=True)
    table.add_column("|r|", style="dim")
    for qubit, (x, y, z) in enumerate(view.bloch):
        length = (x * x + y * y + z * z) ** 0.5
        note = "" if length > 0.99 else "  entangled or mixed"
        table.add_row(labels[qubit], f"{(1 - z) / 2:.3f}", f"{length:.2f}{note}")
    return table


@dataclass
class _StateOutput:
    view: StateSummary
    labels: list[str]
    abbreviate: bool = True

    def __rich_console__(
        self, console: Console, options: ConsoleOptions
    ) -> Iterable[RenderableType]:
        del console
        width = options.max_width
        yield Text(_qubit_order(self.labels, width if self.abbreviate else None), style="bold")
        yield _amplitudes(self.view, width, self.abbreviate, STATE_BAR_COLOR)
        if self.view.bloch:
            yield Text("")
            yield _marginals(self.view, self.labels)


@dataclass
class _MeasurementOutput:
    view: StateView
    labels: list[str]
    show_outcomes: bool = True

    def __rich_console__(
        self, console: Console, options: ConsoleOptions
    ) -> Iterable[RenderableType]:
        del console
        reports = self.view.measurements if self.show_outcomes else ()
        for position, result in enumerate(reports):
            if position:
                yield Text()
            yield Text(result.heading(self.view.upto_op), style="bold")
            if result.shots is not None:
                yield Text(result.shot_summary(), style="dim")
            if result.skipped:
                yield Text(f"Unavailable: {result.skipped}", style="dim")
                continue
            yield _measurement_histogram(result, options.max_width)
            if result.omitted:
                yield Text(f"{result.omitted:,} more outcomes", style="dim")
        remaining = self.view.remaining
        if reports:
            yield Text()
        if remaining is None:
            yield Text("All qubits have been measured", style="dim")
            return
        if remaining.skipped:
            yield Text(f"Conditional state unavailable: {remaining.skipped}", style="dim")
            return
        yield Text("Remaining qubits", style="bold")
        yield Text("Ideal simulation", style="dim")
        labels = [
            self.labels[q] if q < len(self.labels) else indexed_name("q", q)
            for q in remaining.qubits
        ]
        order = _qubit_order(labels, max(options.max_width - 13, 3))
        yield Text(f"Basis order  {order}", style="dim")
        for branch in remaining.branches:
            yield Text()
            bits = _middle(branch.bits, max(options.max_width - 17, 1))
            yield Text.assemble(("Measured ", "dim"), (bits, "bold"),
                                (f"  {branch.probability:.2%}", "dim"))
            yield _amplitudes(branch, options.max_width, True, REMAINING_BAR_COLOR)
            yield Text("Bloch vectors (x, y, z)", style="dim")
            for label, (x, y, z) in zip(labels, branch.bloch):
                yield Text(f"{label}  ({x:.2f}, {y:.2f}, {z:.2f})")
        if remaining.omitted:
            yield Text(f"{remaining.omitted:,} more ideal branches", style="dim")


def _measurement_histogram(result: measurements.MeasurementView, width: int) -> Table | Text:
    count_width = max(5, len(f"{result.shots:,}")) + 2 if result.shots is not None else 0
    if width < count_width + 24:
        return _compact_histogram(result, width)
    table = Table(box=None, pad_edge=False)
    table.add_column("Outcome", style="bold", no_wrap=True)
    bars = min(BAR_WIDTH, width - count_width - 21)
    room = width - count_width - 11 - bars
    table.add_column("", no_wrap=True)
    if result.shots is not None:
        table.add_column("Count", justify="right", no_wrap=True)
    table.add_column("Percent", justify="right", no_wrap=True)
    for row in result.outcomes:
        cells: list[str | Text] = [
            _middle(row.bits, room), probability_bar(row.probability, bars, MEASUREMENT_BAR_COLOR)
        ]
        if row.count is not None:
            cells.append(f"{row.count:,}")
        table.add_row(*cells, f"{row.probability:.2%}")
    return table


def _compact_histogram(result: measurements.MeasurementView, width: int) -> Text:
    """Keep the histogram legible when the terminal can't fit four columns."""
    groups = []
    for row in result.outcomes:
        count = f"  {row.count:,}" if row.count is not None else ""
        details = f"{count}  {row.probability:.2%}"
        bits = _middle(row.bits, max(width - len(details), 1))
        group = Text.assemble((bits, "bold"), details, "\n")
        group.append_text(
            probability_bar(row.probability, min(BAR_WIDTH, width), MEASUREMENT_BAR_COLOR)
        )
        groups.append(group)
    return Text("\n").join(groups)


def state(
    view: StateView | None, program: Program | None = None, *, show_outcomes: bool = True,
) -> _StateOutput | _MeasurementOutput | Text:
    """Return measurement outcomes or the state after the cursor as terminal text."""
    if view is None:
        return Text("Computing the state…", style="dim")
    if view.measurements:
        labels = qubit_labels(program.num_qubits, program.qregs) if program else []
        return _MeasurementOutput(view, labels, show_outcomes)
    if view.skipped:
        return Text(f"State not computed: {view.skipped}", style="dim")
    labels = qubit_labels(view.num_qubits or len(view.bloch), program.qregs if program else ())
    return _StateOutput(view, labels)


def status(
    upto: int, ops: list[OpView], line: str | None = None, show_file: bool = False
) -> str:
    """Return the status line: where the cursor is, and the instruction or finding line there."""
    progress = f"After {upto} of {len(ops)} instructions"
    current = ops[upto - 1] if upto > 0 else None
    at = line or (current.at if current else None)
    if at:
        file, _, number = at.rpartition(":")
        if number.isdigit():
            return f"{progress}  |  {source_label(file, int(number), show_file)}"
    if current is not None and at is None:
        return f"{progress}  |  transpiled instruction"
    return progress
