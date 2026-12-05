"""The terminal view: the window's three panes and cursor, drawn with Textual.

Left, the findings, coverage and runs; middle, the source file with the
finding's line and the cursor's line marked; right, the circuit around the
cursor and the state after it. The same keys as the window move the cursor,
and every piece of data comes from ``core.query`` and ``core.viewer``.

Nothing has focus at start, so the arrow keys move the cursor. Tab cycles
through tab buttons, panes and copy controls. Escape restores cursor keys.
Selecting text with the mouse copies it. Workers read and analyse the run
and compute states while the screen keeps answering keys.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

from pydantic import BaseModel, Field
from rich.console import RenderableType
from rich.text import Text
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, Vertical
from textual.events import Click, Resize, TextSelected
from textual.css.scalar import Scalar
from textual.widget import Widget
from textual.widgets import Button, OptionList, Static, Tab, TabbedContent, TabPane, Tabs
from textual.widgets.option_list import Option, OptionDoesNotExist

from ..core import clipboard, drawings, query, runfile, viewer
from ..core.errors import QisDebugError
from ..core.model import Finding, Run
from ..core.query import ProgramView, RunDiff, StateView
from . import cursor as stepping
from . import diagram, panes, views
from .appearance import ColorModeScreen, restore_color_mode
from .circuit import CircuitView, SteppingCircuitView
from .compare import CircuitComparePicker, ComparisonScreen
from .diagram import ROWS_PER_QUBIT as QUBIT_ROWS
from .coverage import CoveragePane
from .help import QuickActions, ShortcutsScreen
from .runs import RunsList, TrashRunsPrompt
from .source import SourceTabs, SourceView

WATCH_SECONDS = 3.0
STATE_TOP_K = 16
TAB_LISTS = {"findings": "finding-list", "coverage": "coverage-list", "runs": "run-list"}


class Shown(BaseModel):
    """What the screen shows of the open run: the run, the cursor and what is selected."""

    run: Run | None = None
    overview: viewer.Overview | None = None
    views: dict[str, ProgramView] = Field(default_factory=dict)
    cursor: stepping.Cursor | None = None
    selected: Finding | None = None
    folded: dict[str, set[int]] = Field(default_factory=dict)
    diff: RunDiff | None = None
    newer: list[query.RunSummary] = Field(default_factory=list)
    source_changed: bool = False
    state: StateView | None = None

    def finding_index(self, finding_id: str | None) -> int:
        """Return the position of a finding in the list, or -1."""
        findings = self.overview.findings if self.overview else []
        return next((i for i, f in enumerate(findings) if f.id == finding_id), -1)

    def gate_findings(self) -> tuple[diagram.GateFinding, ...]:
        """Return the findings that identify gates in the active circuit."""
        if self.overview is None or self.cursor is None:
            return ()
        targets = []
        for finding in self.overview.findings:
            at = finding.target
            if at is not None and at.program == self.cursor.program and at.op_start is not None:
                end = at.op_end if at.op_end is not None else at.op_start
                targets.append(diagram.GateFinding(at.op_start, end, finding.severity))
        return tuple(targets)


@dataclass(slots=True)
class CircuitPaneState:
    """What the circuit pane shows and how it is scrolled.

    ``scrolled`` is the first column the reader scrolled the diagram to and
    the cursor it was scrolled at; moving the cursor brings the window back.
    """

    qiskit_text: bool = False
    zoomed: bool = False
    unzoomed_width: Scalar | None = None
    scrolled: tuple[int, tuple[str, int]] | None = None
    window: diagram.Drawn | None = None
    drawn_program: str | None = None


# Textual runs a key's action by calling the public ``action_<name>`` method,
# so one public method per key is how a Textual app is built, not a class
# doing too much.
class QisDebugApp(App[None]):  # pylint: disable=too-many-public-methods
    """The terminal view of one run."""

    TITLE = "QisDebug"
    CSS_PATH = "app.tcss"
    AUTO_FOCUS = None
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("left", "move('previous')", "instruction", show=False),
        Binding("right", "move('next')", "instruction", key_display="← →"),
        Binding("up", "line(-1)", "line", show=False),
        Binding("down", "line(1)", "line", key_display="↑ ↓"),
        Binding("pageup", "page_source(-1)", "page up", show=False),
        Binding("pagedown", "page_source(1)", "page down", show=False),
        Binding("left_square_bracket", "move('previous_function')", "function", show=False),
        Binding(
            "right_square_bracket", "move('next_function')", "skip function", key_display="[ ]"
        ),
        Binding("home", "move('first')", "start", show=False),
        Binding("end", "move('last')", "end", show=False),
        Binding("n", "finding(1)", "finding", key_display="n N"),
        Binding("N", "finding(-1)", "previous finding", show=False),
        Binding("p", "program(1)", "circuit", key_display="p P"),
        Binding("P", "program(-1)", "previous circuit", show=False),
        Binding("f", "fold", "fold"),
        Binding("F,shift+f", "fold(True)", "fold all"),
        Binding("z", "zoom", "full screen"),
        Binding("shift+left", "scroll_circuit(-4, 0)", "scroll circuit", show=False),
        Binding("shift+right", "scroll_circuit(4, 0)", "scroll circuit right", show=False),
        Binding("shift+up", f"scroll_circuit(0, -{QUBIT_ROWS})", "scroll circuit up", show=False),
        Binding(
            "shift+down", f"scroll_circuit(0, {QUBIT_ROWS})", "scroll circuit down", show=False
        ),
        Binding("d", "qiskit_drawing", "Qiskit drawing"),
        Binding("c", "compare_sides", "compare"),
        Binding("C,shift+c", "compare_sides(True)", "compare circuits"),
        Binding("r", "rerun", "rerun"),
        Binding("o", "open_newer", "open newer", show=False),
        Binding("j", "jump", "jump to difference", show=False),
        Binding("1", "tab('findings')", "findings", show=False),
        Binding("2", "tab('coverage')", "coverage", show=False),
        Binding("3", "tab('runs')", "runs", show=False),
        Binding("less_than_sign", "resize('left', -4)", "resize", key_display="< > - ="),
        Binding("greater_than_sign", "resize('left', 4)", "wider left pane", show=False),
        Binding("minus", "resize('right', -4)", "narrower right pane", show=False),
        Binding("equals_sign,plus", "resize('right', 4)", "wider right pane", show=False),
        Binding("0", "reset_panes", "reset pane sizes", show=False),
        Binding("t", "change_theme", "color mode"),
        Binding("question_mark", "show_shortcuts", "Keyboard shortcuts"),
        Binding("tab", "tab_key(1)", "next control", priority=True),
        Binding("shift+tab", "tab_key(-1)", "previous control", show=False, priority=True),
        Binding("enter,space", "enter_tab", "Open tab", show=False),
        Binding("escape", "release", "cursor keys", show=False),
        Binding("q", "quit", "quit"),
    ]

    def __init__(self, run_path: Path, runner: viewer.Runner = viewer.run_child) -> None:
        super().__init__()
        self.path = run_path
        self.runner = runner
        self.shown = Shown()
        self.message: str | None = None
        self.busy = False
        self.pane = CircuitPaneState()
        self.latest = viewer.Latest()

    def compose(self) -> ComposeResult:
        """Lay out the toolbar, banner and three panes."""
        with Horizontal(id="toolbar"):
            yield Static("QisDebug", id="app-title")
            yield Static("Reading the run…", id="top")
        yield Static("", id="banner")
        with Horizontal(id="main"):
            with Vertical(id="left"):
                with TabbedContent(id="tabs"):
                    with TabPane("Findings", id="findings"):
                        yield panes.FindingsList(id="finding-list")
                        with panes.Pane(id="detail-box"):
                            yield panes.CopyAction("finding")
                            yield Static("", id="detail")
                    with TabPane("Coverage", id="coverage"):
                        yield CoveragePane()
                    with TabPane("Runs", id="runs"):
                        yield Button("Select all", id="select-all-runs", disabled=True)
                        yield RunsList()
                        with panes.Pane(id="comparison-box"):
                            yield Static(views.runs_hint(None), id="comparison")
            yield panes.Divider("left")
            with Vertical(id="middle"):
                yield SourceTabs()
                yield Static("", id="source-head")
                yield SourceView(widget_id="source")
                yield Static(views.legend(), id="source-key")
            yield panes.Divider("right")
            with Vertical(id="right"):
                with Horizontal(id="circuit-toolbar"):
                    yield Static("", id="circuit-head")
                    yield panes.CopyAction("circuit")
                yield Static("No circuit selected", id="status")
                yield SteppingCircuitView(widget_id="circuit")
                yield panes.Divider("circuit")
                with Horizontal(id="state-toolbar"):
                    yield Static("State", id="state-title")
                    yield panes.CopyAction("state")
                with panes.StatePane(id="state-box"):
                    yield Static("", id="state")
        yield QuickActions()

    def on_mount(self) -> None:
        """Read the run, enable tab button focus, then watch for newer recordings."""
        restore_color_mode(self, self.path)
        self.watch(self, "theme", self._draw_circuit, init=False)
        for tabs in self.query("#tabs Tabs").results(Tabs):
            tabs.can_focus = False
        for tab in self.query("#tabs Tab"):
            tab.can_focus = True
        self._load()
        self.set_interval(WATCH_SECONDS, self._poll_runs)

    def action_change_theme(self) -> None:
        """Open the color mode picker."""
        self.push_screen(ColorModeScreen(self.path))

    def action_show_shortcuts(self) -> None:
        """Open the keyboard shortcuts popup."""
        if not isinstance(self.screen, ShortcutsScreen):
            self.push_screen(ShortcutsScreen())

    def action_show_help_panel(self) -> None:
        """Open the same shortcuts popup from the command palette's Keys entry."""
        screen = self.screen
        if isinstance(screen, ComparisonScreen):
            screen.action_shortcuts()
        else:
            self.action_show_shortcuts()

    @work(thread=True, exclusive=True, group="load")
    def _load(self) -> None:
        """Show the run as it is, then again once its analysis has finished."""
        try:
            run = runfile.read(self.path)
            first = viewer.summarize(self.path, run)
            self.call_from_thread(self._start, run, first)
            if first.analysing:
                run = query.load(self.path)[1]
                self.call_from_thread(self._start, run, viewer.summarize(self.path, run))
        except QisDebugError as error:
            self.call_from_thread(self._say, str(error))

    async def _start(self, run: Run, overview: viewer.Overview) -> None:
        """Show ``overview`` and put the cursor on its first finding, or a circuit's end."""
        overview = overview.model_copy(update={"findings": views.order_findings(overview.findings)})
        await self.query_one(SourceTabs).show_files(overview.files)
        self.shown = Shown(run=run, overview=overview)
        self.query_one("#source", SourceView).show(None, None)
        header = self.query_one("#source-head", Static)
        header.update("Source")
        header.display = len(overview.files) <= 1
        self.query_one("#source-key", Static).display = False
        for action in self.query(panes.CopyAction):
            action.display = False
        self.query_one("#top", Static).update(views.header(overview))
        self._fill_findings(run, overview)
        self.query_one(CoveragePane).show(
            overview.coverage, overview.checks_by_group, len(overview.files) > 1
        )
        self.query_one("#comparison", Static).update(views.runs_hint(overview.baseline))
        self._list_runs()
        self._show_banner()
        self._poll_runs()
        first = next((f for f in overview.findings if f.target is not None), None)
        if first is not None:
            self._select_finding(first)
            return
        program = next((p for p in overview.programs if p.ops > 0), None)
        if program is not None:
            self._move_to(program.id, program.ops)
        elif overview.files:
            self._show_source(overview.files[0])

    def _fill_findings(self, run: Run, overview: viewer.Overview) -> None:
        listed = self.query_one("#finding-list", OptionList)
        listed.clear_options()
        if not overview.findings:
            self.query_one("#detail", Static).update(Text(views.no_findings(overview), style="dim"))
            return
        options: list[Option] = []
        previous = None
        for finding in overview.findings:
            if finding.group != previous:
                previous = finding.group
                options.append(Option(views.group_heading(finding.group), disabled=True))
            labels = views.finding_qubits(finding, run.programs)
            prompt = views.finding_label(finding, labels, len(overview.files) > 1)
            options.append(Option(prompt.append("\n "), id=finding.id))
        listed.add_options(options)
        self.query_one("#detail", Static).update("")

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """Disable (and hide) the main screen's keys while the comparison screen is open."""
        if isinstance(self.screen, (ComparisonScreen, CircuitComparePicker, TrashRunsPrompt)):
            return action in ("quit", "command_palette", "focus_next", "focus_previous")
        if action == "enter_tab":
            return isinstance(self.focused, Tab)
        return True

    def action_compare_sides(self, pick: bool = False) -> None:
        """Open the finding's comparison or choose another circuit."""
        run, overview, cursor = self.shown.run, self.shown.overview, self.shown.cursor
        finding = self.shown.selected
        if not (run and overview and cursor):
            return
        if not pick and finding and finding.target and finding.target.compared_with:
            self.push_screen(ComparisonScreen(self.path, run, finding.id))
        else:
            self.push_screen(CircuitComparePicker(self.path, run, cursor.program, overview))

    def on_text_selected(self, _: TextSelected) -> None:
        """Copy text as soon as a mouse selection ends."""
        text = self.screen.get_selected_text()
        if text and text.strip():
            self.copy_to_clipboard(text)
            lines = text.count("\n") + 1
            self.notify(f"Copied {lines} line{'' if lines == 1 else 's'}", timeout=2)

    def action_copy_pane(self, target: str) -> None:
        """Copy a pane: the circuit as a picture (in text over SSH), the state or a finding."""
        text = ""
        if target == "circuit":
            if not clipboard.remote() and self.shown.cursor is not None:
                self._copy_picture(self.shown.cursor.program, self.shown.cursor.upto)
                return
            text = self.query_one("#circuit", CircuitView).plain_text()
        elif target == "state" and self.shown.state is not None:
            view = self.shown.views.get(self.shown.state.program)
            text = views.state_text(self.shown.state, view.program if view else None)
        elif target == "finding" and self.shown.selected is not None:
            text = query.finding_text(self.shown.selected)
        if text.strip():
            self.copy_to_clipboard(text.rstrip("\n"))
            self.notify(f"Copied the {target}", timeout=2)

    @work(thread=True, exclusive=True, group="copy-picture")
    def _copy_picture(self, program: str, upto: int) -> None:
        """Copy Qiskit's drawing of the circuit up to the cursor as an image, or as text."""
        if self.shown.run is None:
            return
        picture = drawings.picture(self.shown.run, program, upto)
        if picture.png_b64 is not None and clipboard.copy_image(base64.b64decode(picture.png_b64)):
            self.call_from_thread(self.notify, "Copied the circuit as an image", timeout=2)
            return
        why = picture.skipped or "no clipboard tool takes images here"
        self.call_from_thread(self._copy_circuit_text, f"Copied the circuit as text ({why})")

    def _copy_circuit_text(self, note: str) -> None:
        """Copy the circuit pane's text drawing and say why it is not a picture."""
        self.copy_to_clipboard(self.query_one("#circuit", CircuitView).plain_text())
        self.notify(note, timeout=4)

    def copy_to_clipboard(self, text: str) -> None:
        """Copy ``text`` with the system's clipboard tool, and with Textual's terminal escape.

        The escape (OSC 52) is all that reaches the user's machine over SSH,
        but macOS Terminal ignores it, so a local session also uses the
        platform's own tool.
        """
        super().copy_to_clipboard(text)
        if not clipboard.remote():
            clipboard.copy(text)

    def _say(self, message: str | None) -> None:
        """Show ``message`` in the banner (or clear it)."""
        self.message = message
        self._show_banner()

    def _show_banner(self) -> None:
        """Show the newest message, the newer-run notice, or nothing."""
        banner = self.query_one("#banner", Static)
        parts: list[Text] = []
        if self.busy:
            parts.append(Text("Running the script again…", style="yellow"))
        if self.message:
            parts.append(Text(self.message, style="yellow"))
        overview = self.shown.overview
        if overview is not None and overview.raised:
            parts.append(Text(overview.raised[:1].upper() + overview.raised[1:], style="red"))
        if self.shown.newer:
            newest = self.shown.newer[0].id
            parts.append(Text(f"A newer run of this script was recorded: {newest}  (o opens it)"))
        elif self.shown.source_changed and not self.busy and overview and overview.can_rerun:
            parts.append(views.rerun_prompt())
        banner.update(Text("\n").join(parts))
        banner.display = bool(parts)

    def _view(self, program: str) -> ProgramView | None:
        """Return the view of ``program``, read once per run."""
        if program not in self.shown.views and self.shown.run is not None:
            try:
                self.shown.views[program] = query.program(self.shown.run, program)
            except QisDebugError as error:
                self._say(str(error))
                return None
        return self.shown.views.get(program)

    def _move_to(self, program: str, upto: int, line: str | None = None) -> None:
        """Put the cursor after ``upto`` instructions of ``program`` and follow it everywhere.

        ``line`` puts it on a finding's line at that point rather than on the
        last instruction's line.
        """
        view = self._view(program)
        if view is None:
            return
        upto = max(0, min(upto, len(view.ops)))
        self.shown.cursor = stepping.Cursor(program=program, upto=upto, line=line)
        op = view.ops[upto - 1] if upto > 0 else (view.ops[0] if view.ops else None)
        where = stepping.split_at(line or (op.at if op is not None else None))
        if where is not None:
            self._show_source(where[0], focus=where[1])
        else:
            self._mark_source()
        self._draw_circuit()
        files = self.shown.overview.files if self.shown.overview else []
        self.query_one("#status", Static).update(
            views.status(upto, view.ops, line, len(files) > 1)
        )
        self.shown.state = None
        self.query_one("#state", Static).update(views.state(None))
        self.query_one("#copy-state", panes.CopyAction).display = False
        self._compute_state(program, upto)

    @work(thread=True, exclusive=True, group="state")
    def _compute_state(self, program: str, upto: int) -> None:
        """Compute the state after the cursor and show it, unless the cursor has moved on."""
        if self.shown.run is None:
            return
        try:
            wanted = self.latest.want(program, upto)
            found = query.state(self.shown.run, program, upto, STATE_TOP_K, wanted)
        except QisDebugError as error:
            found = StateView(program=program, upto_op=upto, skipped=str(error))
        self.call_from_thread(self._show_state, found)

    def _show_state(self, found: StateView) -> None:
        """Show ``found`` if it is still the state at the cursor."""
        if self.shown.cursor is None or (found.program, found.upto_op) != (
            self.shown.cursor.program,
            self.shown.cursor.upto,
        ):
            return
        self.shown.state = found
        view = self.shown.views.get(found.program)
        self.query_one("#state", Static).update(views.state(found, view.program if view else None))
        self.query_one("#copy-state", panes.CopyAction).display = True

    @on(CircuitView.Resized)
    def _draw_circuit(self) -> None:
        """Draw the circuit at the cursor, fitted to the pane's width."""
        if self.shown.cursor is None or self.shown.overview is None:
            return
        view = self._view(self.shown.cursor.program)
        if view is None:
            return
        pane = self.query_one("#circuit", CircuitView)
        program = self.shown.cursor.program
        if program != self.pane.drawn_program:
            self.pane.drawn_program, pane.top = program, 0
        at = (program, self.shown.cursor.upto)
        if self.pane.scrolled is not None and self.pane.scrolled[1] != at:
            self.pane.scrolled = None
        if self.pane.qiskit_text:
            pane.message(Text("Drawing with Qiskit…", style="dim"))
            self._draw_qiskit(program, self.shown.cursor.upto, max(pane.size.width - 2, 40))
        else:
            self.pane.window = diagram.draw_window(
                view,
                self.shown.cursor.upto,
                max(pane.size.width - 2, 40),
                diagram.Options(
                    folded=self.shown.folded.get(program),
                    first=self.pane.scrolled[0] if self.pane.scrolled else None,
                    findings=self.shown.gate_findings(), light=not self.current_theme.dark,
                ),
            )
            pane.show([row.copy() for row in self.pane.window.rows], pinned=2)
        name = view.program.name or program
        duplicate = any(
            p.id != program and p.ops > 0 and (p.name or p.id) == name
            for p in self.shown.overview.programs
        )
        head = Text(f"{name} ({program})" if duplicate else name, style="bold")
        if self.pane.qiskit_text:
            head.append("  Qiskit's drawing", style="dim")
        self.query_one("#circuit-head", Static).update(head)
        self.query_one("#copy-circuit", panes.CopyAction).display = True

    @work(thread=True, exclusive=True, group="qiskit-draw")
    def _draw_qiskit(self, program: str, upto: int, width: int) -> None:
        """Show Qiskit's own text drawing of the circuit up to the cursor."""
        if self.shown.run is None:
            return
        try:
            drawn = drawings.drawing_text(self.shown.run, program, upto, width)
            shown = Text(drawn.text) if drawn.text else Text(f"Not drawn: {drawn.skipped}", "dim")
        except QisDebugError as error:
            shown = Text(str(error), style="yellow")
        self.call_from_thread(self.query_one("#circuit", CircuitView).show, list(shown.split("\n")))

    @on(CircuitView.Picked, "#circuit")
    def _gate_picked(self, event: CircuitView.Picked) -> None:
        if self.shown.cursor is not None:
            self._move_to(self.shown.cursor.program, event.upto)

    @on(CircuitView.Sideways)
    def _scrolled_sideways(self, event: CircuitView.Sideways) -> None:
        """Move the diagram's window ``columns`` sideways, leaving the cursor where it is."""
        self.action_scroll_circuit(event.columns, 0)

    def action_scroll_circuit(self, columns: int, rows: int) -> None:
        """Scroll the circuit pane sideways by ``columns`` and down by ``rows``.

        The qubit names stay on the left and the top rows stay put; moving
        the cursor brings the cursor's column back into view.
        """
        pane = self.query_one("#circuit", CircuitView)
        if rows:
            pane.scroll_rows(rows)
        cursor = self.shown.cursor
        if not columns or self.pane.qiskit_text or self.pane.window is None or cursor is None:
            return
        last = max(self.pane.window.total - 1, 0)
        first = min(max(self.pane.window.start + columns, 0), last)
        if first != self.pane.window.start:
            self.pane.scrolled = (first, (cursor.program, cursor.upto))
            self._draw_circuit()

    def action_zoom(self) -> None:
        """Show the circuit over the whole terminal, or put the panes back.

        The cursor keys still step through it; ``z`` or Esc closes it.
        """
        self.pane.zoomed = not self.pane.zoomed
        right = self.query_one("#right")
        # A width the reader dragged would beat the stylesheet, so it is put
        # aside while zoomed and given back after.
        if self.pane.zoomed:
            self.pane.unzoomed_width = right.styles.inline.width
            right.styles.width = None
            if self.focused is not None:
                self.query_one("#circuit", CircuitView).focus(scroll_visible=False)
        else:
            right.styles.width = self.pane.unzoomed_width
        self.screen.set_class(self.pane.zoomed, "zoomed")

    def action_qiskit_drawing(self) -> None:
        """Switch the circuit pane between qisdebug's diagram and Qiskit's text drawing."""
        self.pane.qiskit_text = not self.pane.qiskit_text
        self._draw_circuit()

    def _show_source(self, file: str, focus: int | None = None) -> None:
        """Show ``file`` in the source pane (reading it once) and mark the lines."""
        source = self.query_one("#source", SourceView)
        if source.file != file and self.shown.run is not None:
            tabs = self.query_one(SourceTabs)
            tabs.select_file(file)
            try:
                excerpt = query.source_file(self.shown.run, file)
                kinds = viewer.source_instruction_kinds(
                    self.shown.run, file, {line.number for line in excerpt.lines if line.marked}
                )
                source.show(file, excerpt, instruction_kinds=kinds)
            except QisDebugError as error:
                source.show(file, None, str(error))
            self.query_one("#source-key", Static).display = bool(source.instruction_kinds)
            head = source.caption(not tabs.display)
            header = self.query_one("#source-head", Static)
            header.update(head)
            header.display = bool(head)
        self._mark_source(focus)

    @on(Tabs.TabActivated, "#source-files")
    def _source_tab_selected(self, event: Tabs.TabActivated) -> None:
        if isinstance(tabs := event.tabs, SourceTabs) and event.tab.id == tabs.active:
            if file := tabs.selected_file:
                self._show_source(file)

    def _mark_source(self, focus: int | None = None) -> None:
        """Mark the finding's line and the cursor's line in the source pane."""
        source = self.query_one("#source", SourceView)
        findings: dict[int, str] = {}
        for finding in self.shown.overview.findings if self.shown.overview else []:
            if finding.at is not None and finding.at.file == source.file:
                if findings.get(finding.at.line) != "problem":
                    findings[finding.at.line] = finding.severity
        selected = self.shown.selected.at if self.shown.selected else None
        in_file = selected is not None and selected.file == source.file
        finding_line = selected.line if selected is not None and in_file else None
        cursor_line = None
        at = self.shown.cursor
        view = self.shown.views.get(at.program) if at is not None else None
        if at is not None and view is not None:
            last = view.ops[at.upto - 1].at if at.upto > 0 else None
            where = stepping.split_at(at.line or last)
            if where is not None and where[0] == source.file:
                cursor_line = where[1]
        source.mark(findings, finding_line, cursor_line, focus)

    def _select_finding(self, finding: Finding) -> None:
        """Select ``finding``: show its detail and move the cursor to what it points at."""
        self.shown.selected = finding
        self.query_one("#copy-finding", panes.CopyAction).display = True
        self.query_one("#detail", Static).update(Text("Reading the finding…", style="dim"))
        self._read_detail(finding.id)
        view = self._view(finding.target.program) if finding.target is not None else None
        stop = next((s for s in view.stops if s.finding == finding.id), None) if view else None
        if view is not None and stop is not None:
            self._move_to(view.program.id, stop.upto, stop.at)
        if finding.at is not None:
            self._show_source(finding.at.file, focus=finding.at.line)
        findings = self.query_one("#finding-list", OptionList)
        try:
            row = findings.get_option_index(finding.id)
        except OptionDoesNotExist:
            row = None
        if row is not None and findings.highlighted != row:
            findings.highlighted = row

    @work(thread=True, exclusive=True, group="detail")
    def _read_detail(self, finding_id: str) -> None:
        """Read a finding's detail and show it."""
        run, overview = self.shown.run, self.shown.overview
        if run is None:
            return
        try:
            found = query.finding_detail(run, finding_id)
            labels = views.finding_qubits(found.finding, run.programs)
            detail: RenderableType = views.finding_detail(
                found, labels, bool(overview and len(overview.files) > 1)
            )
        except QisDebugError as error:
            detail = Text(str(error), style="yellow")
        self.call_from_thread(self.query_one("#detail", Static).update, detail)

    @on(OptionList.OptionSelected, "#finding-list")
    def _finding_chosen(self, event: OptionList.OptionSelected) -> None:
        """Select the finding picked in the list."""
        if self.shown.overview is None:
            return
        finding = next((f for f in self.shown.overview.findings if f.id == event.option.id), None)
        if finding is not None:
            self._select_finding(finding)
            self.set_focus(None)

    @on(SourceView.Picked)
    def _line_picked(self, event: SourceView.Picked) -> None:
        """Go to the clicked line."""
        self._go_to_line(event.file, event.line)

    def _go_to_line(self, file: str, line: int) -> None:
        """Select the finding on ``line``, or move the cursor to what the line added."""
        findings = self.shown.overview.findings if self.shown.overview else []
        here = [f for f in findings if f.at and (f.at.file, f.at.line) == (file, line)]
        if here:
            self._select_finding(here[0])
        else:
            self._resolve_line(f"{file}:{line}")

    @on(CoveragePane.GoTo)
    def _coverage_go_to(self, event: CoveragePane.GoTo) -> None:
        """Show a line a check examined."""
        self.action_go_to_source(event.file, event.line)

    def action_go_to_source(self, file: str, line: int) -> None:
        """Show a linked line and move the circuit cursor when applicable."""
        self.set_focus(None)
        self._show_source(file, focus=line)
        source = self.query_one("#source", SourceView)
        if line in source.clickable():
            self._go_to_line(file, line)
            return
        source.marks = source.marks.model_copy(update={"shown": line})
        source.refresh()

    def action_line(self, direction: int) -> None:
        """Go to the next (or previous) clickable line in the source, as a click on it would.

        Clickable lines recorded instructions or a finding, in file order.
        With none left that way, the source scrolls instead, so the rest of
        the file stays in reach.
        """
        source = self.query_one("#source", SourceView)
        if source.file is None:
            return
        here = source.marks.cursor if source.marks.cursor is not None else -1
        lines = source.clickable()
        ahead = [n for n in lines if (n > here if direction > 0 else n < here)]
        if not ahead:
            self.action_scroll_source(direction)
            return
        target = ahead[0] if direction > 0 else ahead[-1]
        source.marks = source.marks.model_copy(update={"cursor": target})
        self._go_to_line(source.file, target)

    @work(thread=True, exclusive=True, group="line")
    def _resolve_line(self, at: str) -> None:
        """Find what ``at`` added and move the cursor to the end of it."""
        if self.shown.run is None:
            return
        try:
            found = query.ops_at(self.shown.run, at, 1)
        except QisDebugError as error:
            self.call_from_thread(self._say, str(error))
            return
        if found.chosen is not None:
            self.call_from_thread(self._move_to, found.chosen.program, found.chosen.op_end + 1)

    def action_move(self, move: stepping.Move) -> None:
        """Move the cursor with one of the stepping keys."""
        if self.shown.cursor is None:
            return
        program = self.shown.cursor.program
        view = self.shown.views.get(program)
        if view is None:
            return
        upto = stepping.moved(view, self.shown.cursor.upto, move, self.shown.folded.get(program))
        self._move_to(program, upto)

    def action_scroll_source(self, lines: int) -> None:
        """Scroll the source pane by ``lines`` (negative scrolls up).

        ↑ ↓ scroll it once there is no clickable line left that way, so the
        rest of the file stays in reach; Page Up and Page Down scroll a page.
        """
        source = self.query_one("#source", SourceView)
        source.scroll_relative(y=lines, animate=False)

    def action_page_source(self, direction: int) -> None:
        """Scroll the source pane by one page up or down."""
        source = self.query_one("#source", SourceView)
        self.action_scroll_source(direction * max(source.size.height - 2, 1))

    def action_finding(self, direction: int) -> None:
        """Select the next (or previous) finding."""
        if self.shown.overview is None or not self.shown.overview.findings:
            return
        findings = self.shown.overview.findings
        index = self.shown.finding_index(self.shown.selected.id if self.shown.selected else None)
        self._select_finding(findings[(index + direction) % len(findings)])
        self.action_tab("findings")

    def action_program(self, direction: int) -> None:
        """Move the cursor to the end of the next (or previous) circuit."""
        if self.shown.overview is None:
            return
        circuits = [p for p in self.shown.overview.programs if p.ops > 0]
        if not circuits:
            return
        current = self.shown.cursor.program if self.shown.cursor else None
        index = next((i for i, p in enumerate(circuits) if p.id == current), -1)
        chosen = circuits[(index + direction) % len(circuits)]
        self._move_to(chosen.id, chosen.ops)

    def action_fold(self, all_groups: bool = False) -> None:
        """Toggle folding for the current group or the whole circuit."""
        cursor = self.shown.cursor
        view = self.shown.views.get(cursor.program) if cursor else None
        if cursor is None or view is None:
            return
        folded = self.shown.folded.setdefault(cursor.program, set())
        diagram.toggle_folds(view, cursor.upto, folded, all_groups=all_groups)
        self._draw_circuit()

    def action_tab(self, tab: str) -> None:
        """Show one of the left-hand tabs."""
        self.query_one("#tabs", TabbedContent).active = tab
        if self.focused is not None and self.focused.id in TAB_LISTS.values():
            self.call_after_refresh(self._enter_list, tab)

    @on(Click, "#tabs Tab")
    def _clicked_tab(self) -> None:
        self.set_focus(None)

    def action_enter_tab(self) -> None:
        """Open the focused tab button and enter its list."""
        tabs = self.query_one("#tabs", TabbedContent)
        for pane in TAB_LISTS:
            if tabs.get_tab(pane) is self.focused:
                tabs.active = pane
                self.call_after_refresh(self._enter_list, pane)
                break

    def action_release(self) -> None:
        """Return focus to the debugger cursor and close the enlarged circuit."""
        if self.pane.zoomed:
            self.action_zoom()
        self.set_focus(None)

    def action_tab_key(self, direction: int) -> None:
        """Cycle keyboard focus through the visible main controls."""
        drawing = [self.query_one("#circuit"), self.query_one("#copy-circuit")]
        if self.pane.zoomed:
            panes.cycle_focus(drawing, self.focused, direction)
            return
        tabs = self.query_one("#tabs", TabbedContent)
        controls: list[Widget] = [tabs.get_tab(pane) for pane in TAB_LISTS]
        if tabs.active == "findings":
            controls.append(self.query_one("#copy-finding"))
        controls.append(self.query_one(SourceTabs))
        source = self.query_one("#source", SourceView)
        if source.file:
            controls.append(source)
        if self.shown.cursor:
            controls.extend([*drawing, self.query_one("#state-box"), self.query_one("#copy-state")])
        current = self.focused
        if isinstance(current, OptionList):
            current = tabs.get_tab(tabs.active)
        panes.cycle_focus(controls, current, direction)

    def _enter_list(self, tab: str) -> None:
        """Give the arrow keys to ``tab``'s list, with an entry highlighted."""
        panes.focus_list(self.query_one(f"#{TAB_LISTS[tab]}", OptionList))

    def action_rerun(self) -> None:
        """Run the script again and switch to the new run."""
        if self.shown.overview is None or self.busy:
            return
        if not self.shown.overview.can_rerun:
            self._say(f"Cannot rerun: {self.shown.overview.rerun_refused}")
            return
        self.busy = True
        self._show_banner()
        self._rerun_script()

    @work(thread=True, exclusive=True, group="rerun")
    def _rerun_script(self) -> None:
        """Rerun in a child process, then open the new run."""
        message = None
        try:
            if self.shown.run is not None:
                self.path, code = viewer.rerun(self.path, self.shown.run, self.runner)
                message = f"The script exited {code}." if code else None
        except QisDebugError as error:
            message = str(error)
        self.busy = False
        self.call_from_thread(self._say, message)
        self.call_from_thread(self._load)

    def action_open_newer(self) -> None:
        """Open the newest run of this script recorded since this one."""
        if self.shown.newer:
            self._open_run(self.shown.newer[0].id)

    def _open_run(self, ref: str) -> None:
        """Switch to another run in the same directory."""
        if self.query_one(RunsList).trashing:
            return
        try:
            self.path = query.resolve_run(ref, self.path.parent)
        except QisDebugError as error:
            self._say(str(error))
            return
        self.shown.newer = []
        self._say(None)
        self._load()

    def _poll_runs(self) -> None:
        """Look for newer recordings and code changes."""
        if self.shown.run is not None:
            self._find_updates(self.path, self.shown.run)

    @work(thread=True, exclusive=True, group="watch")
    def _find_updates(self, path: Path, run: Run) -> None:
        newer = viewer.newer_runs(path, run)
        self.call_from_thread(self._apply_updates, run, newer, viewer.source_changed(run))

    def _apply_updates(self, run: Run, newer: list[query.RunSummary], changed: bool) -> None:
        if self.shown.run is not run:
            return
        if (newer, changed) == (self.shown.newer, self.shown.source_changed):
            return
        self.shown.newer, self.shown.source_changed = newer, changed
        self._show_banner()

    def _list_runs(self) -> None:
        """Fill the runs tab."""
        baseline = self.shown.overview.baseline if self.shown.overview else None
        self.query_one(RunsList).load(self.path, baseline)

    @on(RunsList.Trashed)
    def _runs_trashed(self, event: RunsList.Trashed) -> None:
        if self.shown.overview:
            self.shown.overview.baseline = event.result.baseline
        self.query_one(RunsList).show_runs(event.remaining, self.path, event.result.baseline)

    @on(Button.Pressed, "#select-all-runs")
    def _select_all_runs(self) -> None:
        self.query_one(RunsList).action_toggle_all()

    @on(OptionList.OptionSelected, "#run-list")
    def _run_chosen(self, event: OptionList.OptionSelected) -> None:
        """Open the run picked in the runs tab."""
        if event.option.id is not None and event.option.id != query.run_id(self.path):
            self.set_focus(None)
            self._open_run(event.option.id)

    @on(RunsList.Baseline)
    def _baseline_chosen(self, event: RunsList.Baseline) -> None:
        """Analyse the open run again, compared with the highlighted run."""
        self._say("Comparing with the new baseline…")
        self._analyse_against(event.run_id)

    @work(thread=True, exclusive=True, group="baseline")
    def _analyse_against(self, other: str) -> None:
        """Re-analyse with ``other`` as the baseline, then show the new findings."""
        try:
            overview = viewer.use_baseline(self.path, query.resolve_run(other, self.path.parent))
            run = query.load(self.path)[1]
        except QisDebugError as error:
            self.call_from_thread(self._say, str(error))
            return
        self.call_from_thread(self._say, None)
        self.call_from_thread(self._start, run, overview)

    @on(RunsList.Compare)
    def _compare_runs(self, event: RunsList.Compare) -> None:
        """Compare the open run with the highlighted one."""
        self._read_comparison(event.run_id)

    @work(thread=True, exclusive=True, group="compare")
    def _read_comparison(self, other: str) -> None:
        """Compare this run (as a) with ``other`` (as b) and show the result."""
        if self.shown.run is None:
            return
        try:
            other_path, other_run = query.load(other, self.path.parent)
            diff = query.compare(
                self.shown.run, other_run, query.run_id(self.path), query.run_id(other_path)
            )
        except QisDebugError as error:
            self.call_from_thread(self._say, str(error))
            return
        self.shown.diff = diff
        other_manifest = other_run.manifest
        text = views.comparison(
            diff,
            self.shown.run.manifest.started,
            (other_manifest.script, other_manifest.started),
        )
        if any(p.first_divergent_op is not None for p in diff.programs):
            text.append("\nj moves the cursor to the first difference", style="dim")
        self.call_from_thread(self.query_one("#comparison", Static).update, text)

    def action_jump(self) -> None:
        """Move the cursor to the first instruction that differs in the last comparison."""
        if self.shown.diff is None:
            return
        entry = next((p for p in self.shown.diff.programs if p.change is not None), None)
        if entry is not None and entry.change is not None:
            upto = entry.change.a_start + int(entry.change.a_end > entry.change.a_start)
            self._move_to(entry.program_a, upto, entry.at_a)

    @on(panes.Divider.Dragged)
    def _divider_dragged(self, event: panes.Divider.Dragged) -> None:
        """Resize the panes on either side of a dragged divider."""
        screen = self.screen.size
        if event.edge == "left":
            left = self.query_one("#left")
            left.styles.width = panes.width_left_of(left.region, screen.width, event.x)
        elif event.edge == "right":
            right = self.query_one("#right")
            right.styles.width = panes.width_right_of(right.region, screen.width, event.x)
        else:
            circuit = self.query_one("#circuit")
            column = self.query_one("#right").region.height
            circuit.styles.max_height = None
            circuit.styles.height = panes.height_above(circuit.region, column, event.y)
        self.call_after_refresh(self._draw_circuit)

    def action_resize(self, edge: panes.Edge, step: int) -> None:
        """Make the left or right pane ``step`` columns wider (narrower when negative)."""
        pane = self.query_one(f"#{edge}")
        pane.styles.width = panes.nudged(pane.region.width, step, self.screen.size.width)
        self.call_after_refresh(self._draw_circuit)

    def action_reset_panes(self) -> None:
        """Put every pane back to its starting size."""
        for selector in ("#left", "#right", "#circuit"):
            pane = self.query_one(selector)
            for rule in ("width", "height", "max_height"):
                pane.styles.inline.clear_rule(rule)
            pane.refresh(layout=True)
        self.call_after_refresh(self._draw_circuit)

    def on_resize(self, event: Resize) -> None:
        """Share space between panes when their preferred widths would overflow."""
        self.screen.set_class(event.size.width < 100, "compact-panes")
        self.call_after_refresh(self._draw_circuit)
