"""The terminal view's comparison screen for a finding that compares two circuits.

``c`` on an E2 finding shows the baseline run's circuit next to this run's;
on a P5 finding, the circuit as built next to the transpiled one. Each
column shows its circuit around its cursor, its exact outcomes and the
state at the cursor, and the top line says whether the two states agree.
For E2 ← → move both cursors together (the gates are aligned); for P5 they
move the transpiled side and Shift+← → the built side. Escape goes back.

The comparison and the states are read on worker threads, as in the main
screen, through ``core.comparison``.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import ClassVar

from rich.console import Group, RenderableType
from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.screen import ModalScreen, Screen
from textual.widgets import Button, OptionList, Static
from textual.widgets.option_list import Option

from ..core import comparison, viewer
from ..core.errors import QisDebugError
from ..core.model import Run
from ..core.query import StateView
from . import diagram, views
from .circuit import CircuitView
from .help import QuickActions, ShortcutsScreen

STATE_TOP_K = 8


def outcomes(side: comparison.Side) -> Text:
    """Return a side's sampled or ideal outcomes as bars, largest first."""
    if side.outcomes_skipped:
        return Text(f"Outcomes not computed: {side.outcomes_skipped}", style="dim")
    if side.shots is None:
        text = Text("Expected outcomes\n", style="bold")
    else:
        text = Text("Recorded outcomes\n", style="bold")
        backend = f" on {side.backend}" if side.backend else ""
        note = f"{side.shots:,} shots{backend} after instruction {side.outcome_position}\n"
        text.append(note, style="dim")
    for key, probability in side.outcomes:
        text.append(f"{key}  ")
        text.append_text(
            views.probability_bar(probability, views.BAR_WIDTH, views.MEASUREMENT_BAR_COLOR)
        )
        text.append(f" {probability:.2%}\n")
    return text


def agreement(compared: comparison.Comparison, pair: comparison.PairState | None) -> Text:
    """Return the top line: the outcome distance and whether the states at the cursors agree."""
    title = f"{compared.rule}  " if compared.rule else ""
    line = Text(title, style="bold")
    line.append(f"{compared.before.title}  vs  {compared.after.title}")
    if compared.distance is not None:
        line.append(f"   Outcome distance {compared.distance:.1%}", style="dim")
    if pair is None:
        line.append("   computing the states…", style="dim")
    elif pair.fidelity is None:
        line.append(f"   {pair.note or ''}", style="dim")
    elif pair.fidelity > comparison.AGREE:
        line.append("   the states at the cursors agree", style="green")
    else:
        line.append(
            f"   the states at the cursors differ: fidelity {pair.fidelity:.4f}", style="red"
        )
    return line


class CircuitComparePicker(ModalScreen[None]):
    """Choose a second circuit in the open run."""

    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape", "dismiss", "Cancel")]
    AUTO_FOCUS = "OptionList"
    DEFAULT_CSS = """
    CircuitComparePicker { align: center middle; background: $background 65%; }
    CircuitComparePicker Vertical {
        width: 56; max-width: 90%; height: auto; padding: 1 2;
        background: $panel; border: solid $primary;
    }
    CircuitComparePicker OptionList { height: auto; max-height: 16; }
    """

    def __init__(self, path: Path, run: Run, current: str, overview: viewer.Overview) -> None:
        super().__init__()
        self.path, self.run, self.current = path, run, current
        self.programs = [p for p in overview.programs if p.ops > 0]

    def compose(self) -> ComposeResult:
        """Show the current circuit and the alternative circuits."""
        names = Counter(p.name or p.id for p in self.programs)
        labels = {
            p.id: f"{p.name} ({p.id})" if p.name and names[p.name] > 1 else p.name or p.id
            for p in self.programs
        }
        with Vertical():
            title = f"Compare {labels.get(self.current, self.current)} with"
            yield Static(Text(title, style="bold"))
            choices = [
                Option(Text(label), id=key) for key, label in labels.items() if key != self.current
            ]
            if choices:
                yield OptionList(*choices)
            else:
                yield Static("There are no other recorded circuits in this run.")

    @on(OptionList.OptionSelected)
    def _choose(self, event: OptionList.OptionSelected) -> None:
        if event.option.id:
            pair = (self.current, event.option.id)
            self.app.switch_screen(ComparisonScreen(self.path, self.run, pair))


class ComparisonScreen(Screen[None]):
    """Two circuits side by side, with their outcomes and the states at their cursors."""

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape,q", "close", "back"),
        Binding("right", "step(1, 0)", "step", key_display="← →"),
        Binding("left", "step(-1, 0)", "step back", show=False),
        Binding("shift+right", "step(0, 1)", "step the other side", key_display="⇧← →"),
        Binding("shift+left", "step(0, -1)", "step the other side back", show=False),
        Binding("home", "ends(0)", "start", show=False),
        Binding("end", "ends(1)", "end", show=False),
        Binding("question_mark", "shortcuts", "Keyboard shortcuts"),
    ]

    DEFAULT_CSS = """
    ComparisonScreen #compare-bar { height: 3; background: $panel; }
    ComparisonScreen #compare-top { width: 1fr; height: 3; padding: 0 1; content-align: left middle; }
    ComparisonScreen #compare-sides { height: 1fr; }
    ComparisonScreen .compare-side { width: 1fr; padding: 0 1; }
    ComparisonScreen .compare-divider { width: 1; height: 1fr; background: $panel-lighten-2; }
    ComparisonScreen .compare-divider:light { background: $panel-darken-2; }
    ComparisonScreen .compare-title { height: 1; text-style: bold; }
    ComparisonScreen CircuitView { height: auto; max-height: 50%; padding: 0 0 1 0; }
    ComparisonScreen .compare-text { height: 1fr; }
    """

    def __init__(self, path: Path, run: Run, selection: str | tuple[str, str]) -> None:
        super().__init__()
        self.path = path
        self.run = run
        self.selection = selection
        self.compared: comparison.Comparison | None = None
        self.uptos = (0, 0)
        self.pair: comparison.PairState | None = None
        self.latest = viewer.Latest()

    def compose(self) -> ComposeResult:
        """Lay out the top line and the two columns."""
        with Horizontal(id="compare-bar"):
            yield Button("Back", id="compare-back", classes="toolbar-action")
            yield Static(Text("Reading the two circuits…", style="dim"), id="compare-top")
        with Horizontal(id="compare-sides"):
            for name in ("before", "after"):
                with Vertical(classes="compare-side"):
                    yield Static("", id=f"{name}-title", classes="compare-title")
                    yield CircuitView(widget_id=f"{name}-circuit")
                    with VerticalScroll(classes="compare-text"):
                        yield Static("", id=f"{name}-text")
                if name == "before":
                    yield Static("", classes="compare-divider")
        yield QuickActions((), (("?", "Shortcuts", "screen.shortcuts"),))

    def on_mount(self) -> None:
        """Read the comparison."""
        self._read()

    @work(thread=True, exclusive=True, group="compare")
    def _read(self) -> None:
        """Read the two circuits, then show them."""
        try:
            selection = self.selection
            found = (
                comparison.comparison(self.path, self.run, selection) if isinstance(selection, str)
                else comparison.circuits(self.path, self.run, *selection)
            )
        except QisDebugError as error:
            message = Text(f"{error}  (Escape goes back)", style="red")
            self.app.call_from_thread(self.query_one("#compare-top", Static).update, message)
            return
        self.app.call_from_thread(self._opened, found)

    def _opened(self, found: comparison.Comparison) -> None:
        """Keep the comparison and put both cursors where it starts."""
        self.compared = found
        self._move(found.start)

    def _move(self, uptos: tuple[int, int]) -> None:
        """Put the cursors at ``uptos`` (baseline side first), redraw and ask for the states."""
        if self.compared is None:
            return
        self.uptos = (
            max(0, min(uptos[0], self.compared.before.length)),
            max(0, min(uptos[1], self.compared.after.length)),
        )
        self.pair = None
        self._draw()
        self._states(self.uptos)

    def _draw(self) -> None:
        """Redraw the top line and both columns at their cursors."""
        compared = self.compared
        if compared is None:
            return
        self.query_one("#compare-top", Static).update(agreement(compared, self.pair))
        for name, side, upto in (
            ("before", compared.before, self.uptos[0]),
            ("after", compared.after, self.uptos[1]),
        ):
            title = Text(side.title)
            title.append(f"  After {upto} of {side.length} instructions", style="dim")
            self.query_one(f"#{name}-title", Static).update(title)
            pane = self.query_one(f"#{name}-circuit", CircuitView)
            pane.can_pick = name == "after" or compared.aligned is None
            drawn = diagram.draw_window(
                side.program, upto, max(pane.size.width, 40),
                diagram.Options(side.target, light=not self.app.current_theme.dark),
            )
            pane.show(drawn.rows, pinned=2)
            state = None if self.pair is None else getattr(self.pair, name)
            body: list[RenderableType] = [outcomes(side), Text("state at the cursor", style="bold")]
            body.append(views.state(state, side.program.program, show_outcomes=False))
            self.query_one(f"#{name}-text", Static).update(Group(*body))

    @work(thread=True, exclusive=True, group="compare-state")
    def _states(self, uptos: tuple[int, int]) -> None:
        """Compute both states at ``uptos`` and show them, unless the cursors have moved on."""
        if self.compared is None:
            return
        wanted = self.latest.want(f"compare:{uptos[0]}", uptos[1])
        try:
            pair = comparison.pair_state(self.compared, uptos, STATE_TOP_K, wanted)
        except QisDebugError as error:
            skipped = StateView(program="", upto_op=0, skipped=str(error))
            pair = comparison.PairState(before=skipped, after=skipped, note=str(error))
        self.app.call_from_thread(self._show_states, uptos, pair)

    def _show_states(self, uptos: tuple[int, int], pair: comparison.PairState) -> None:
        """Show ``pair`` if the cursors are still where it was computed."""
        if uptos != self.uptos:
            return
        self.pair = pair
        self._draw()

    def check_action(self, action: str, parameters: tuple[object, ...]) -> bool | None:
        """Hide stepping one side alone when the sides move together (E2)."""
        aligned = self.compared is not None and self.compared.aligned is not None
        return not (action == "step" and parameters[1:] != (0,) and aligned)

    def action_step(self, own: int, other: int) -> None:
        """Step this run's side by ``own`` (for E2 the baseline follows), or the other side."""
        compared = self.compared
        if compared is None:
            return
        if own:
            after = max(0, min(self.uptos[1] + own, compared.after.length))
            before = compared.aligned[after] if compared.aligned else self.uptos[0]
            self._move((before, after))
        elif other and not compared.aligned:
            self._move((self.uptos[0] + other, self.uptos[1]))

    def action_ends(self, end: int) -> None:
        """Put both cursors at the start (``end`` 0) or at the end of their circuits."""
        compared = self.compared
        if compared is None:
            return
        if end:
            self._move((compared.before.length, compared.after.length))
        else:
            self._move((0, 0))

    @on(CircuitView.Picked)
    def _gate_picked(self, event: CircuitView.Picked) -> None:
        """Choose a gate with the same alignment as keyboard stepping."""
        if event.control.id == "after-circuit":
            self.action_step(event.upto - self.uptos[1], 0)
        else:
            self.action_step(0, event.upto - self.uptos[0])

    def action_shortcuts(self) -> None:
        """Show the keys that apply to the comparison."""
        aligned = self.compared is not None and self.compared.aligned is not None
        shortcuts = (
            ("← / →", "Step both circuits" if aligned else "Step the circuit on the right"),
            ("Home / End", "Start or end of both circuits"),
            ("Esc / q", "Return to the run"),
        )
        if not aligned:
            shortcuts = (
                shortcuts[0], ("Shift+← / →", "Step the circuit on the left"), *shortcuts[1:]
            )
        self.app.push_screen(ShortcutsScreen(shortcuts))

    @on(Button.Pressed, "#compare-back")
    def _go_back(self) -> None:
        self.action_close()

    def action_close(self) -> None:
        """Go back to the main screen."""
        self.app.pop_screen()

    def on_resize(self) -> None:
        """Fit the drawings to the new width."""
        self._draw()
