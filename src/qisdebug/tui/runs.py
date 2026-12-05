"""The terminal's recorded runs and their keyboard actions."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import ClassVar

from rich.style import Style
from rich.text import Text
from textual import on, work
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Horizontal, Vertical
from textual.events import Click
from textual.message import Message
from textual.screen import ModalScreen
from textual.widgets import Button, OptionList, Static
from textual.widgets.option_list import Option
from textual.worker import get_current_worker

from ..core import query, viewer
from ..core.errors import QisDebugError
from . import views
from .panes import DialogButton


class TrashRunsPrompt(ModalScreen[bool]):
    """Confirm that the marked recordings should move to the run trash."""

    AUTO_FOCUS = "#cancel-run-trash"
    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape", "dismiss(False)", "Cancel")]
    DEFAULT_CSS = """
    TrashRunsPrompt { align: center middle; background: $background 65%; }
    TrashRunsPrompt Vertical { width: 58; max-width: 95%; height: auto; padding: 1 2;
        background: $panel; border: solid $primary; }
    TrashRunsPrompt Horizontal { height: auto; align-horizontal: right; margin-top: 1; }
    TrashRunsPrompt DialogButton { width: 1fr; min-width: 0; margin-left: 1; }
    """

    def __init__(self, count: int) -> None:
        super().__init__()
        self.count = count

    def compose(self) -> ComposeResult:
        """Show the recovery location and confirm or cancel controls."""
        with Vertical():
            yield Static(f"Move {self.count} {'run' if self.count == 1 else 'runs'} to trash?")
            yield Static(f"Recordings can be recovered from {viewer.trash_recovery()}.")
            with Horizontal():
                yield DialogButton("Cancel", id="cancel-run-trash")
                yield DialogButton("Move to trash", id="confirm-run-trash")

    @on(Button.Pressed)
    def _pressed(self, event: Button.Pressed) -> None:
        self.dismiss(event.button.id == "confirm-run-trash")


class RunsList(OptionList):
    """The runs in the run's directory; Enter opens one, ``c`` compares it with the open run."""

    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("c", "compare", "Compare"),
        Binding("b", "baseline", "Use as baseline"),
        Binding("space", "mark", "Select run"),
        Binding("ctrl+a", "toggle_all", "Select all other runs"),
        Binding("backspace,delete", "trash", "Move selected runs to trash"),
    ]

    class Trashed(Message):
        """A batch completed and the open run or list may need updating."""

        def __init__(self, result: viewer.TrashedRuns, remaining: list[query.RunSummary]) -> None:
            super().__init__()
            self.result, self.remaining = result, remaining

    def __init__(self) -> None:
        super().__init__(id="run-list")
        self.current: Path | None = None
        self.labels: dict[str, Text] = {}
        self.marked: set[str] = set()
        self.trashing = False

    def _eligible(self) -> set[str]:
        current = query.run_id(self.current) if self.current is not None else None
        return {ref for ref in self.labels if ref != current}

    @work(thread=True, exclusive=True, group="run-list")
    def load(self, path: Path, baseline: str | None) -> None:
        """Read the runs off the UI thread and discard superseded listings."""
        found = query.runs(path.parent)
        if not get_current_worker().is_cancelled:
            self.app.call_from_thread(self.show_runs, found, path, baseline)

    def show_runs(
        self, found: Sequence[query.RunSummary], path: Path, baseline: str | None,
    ) -> None:
        """Refresh the displayed runs and preserve marks on entries still present."""
        self.current = path
        here = path.resolve()
        self.labels = {
            row.id: views.run_label(row, Path(row.path) == here, row.path == baseline)
            for row in found
        }
        self.marked.intersection_update(self._eligible())
        self.clear_options()
        self.add_options([Option(self._prompt(ref), id=ref) for ref in self.labels])
        self._update_select_all()

    def _prompt(self, ref: str) -> Text:
        mark = "[✓] " if ref in self.marked else "[ ] "
        if self.current is not None and ref == query.run_id(self.current):
            checkbox = Text(mark, style="dim")
        else:
            checkbox = Text(mark, style=Style(bold=ref in self.marked, meta={"run_mark": ref}))
        return checkbox.append_text(self.labels[ref]).append("\n ")

    def _toggle(self, ref: str) -> None:
        if not self.trashing and (self.current is None or ref != query.run_id(self.current)):
            self.marked.symmetric_difference_update({ref})
            self.replace_option_prompt(ref, self._prompt(ref))
            self._update_select_all()

    def _update_select_all(self) -> None:
        button = self.screen.query_one("#select-all-runs", Button)
        eligible = self._eligible()
        button.disabled = self.trashing or not eligible
        all_selected = bool(self.marked) and self.marked == eligible
        button.label = "Clear selection" if all_selected else "Select all"

    def action_toggle_all(self) -> None:
        """Select every other run, or clear the selection."""
        if self.trashing:
            return
        eligible = self._eligible()
        previous = self.marked
        self.marked = set() if previous == eligible else eligible
        for ref in previous ^ self.marked:
            self.replace_option_prompt(ref, self._prompt(ref))
        self._update_select_all()
        self.focus()

    async def on_click(self, event: Click) -> None:
        """A click on a checkbox toggles it instead of opening the run."""
        ref = event.style.meta.get("run_mark")
        if ref in self.labels:
            event.prevent_default()
            self._toggle(ref)

    def action_mark(self) -> None:
        """Toggle the highlighted recording's selection."""
        if (ref := self._highlighted_id()) is not None:
            self._toggle(ref)

    def action_trash(self) -> None:
        """Ask before moving the selected recordings."""
        refs = [ref for ref in self.labels if ref in self.marked]
        current = self.current
        if self.trashing or not refs or current is None:
            return

        def confirm(accepted: bool | None) -> None:
            if accepted:
                self.trashing = True
                self._update_select_all()
                self._trash(current, refs)

        self.app.push_screen(TrashRunsPrompt(len(refs)), confirm)

    @work(thread=True, exclusive=True, group="run-trash")
    def _trash(self, current: Path, refs: list[str]) -> None:
        try:
            result = viewer.trash_runs(current, refs)
            remaining = query.runs(current.parent)
        except QisDebugError as error:
            self.app.call_from_thread(self.app.notify, str(error), severity="error")
            return
        finally:
            self.app.call_from_thread(self._finish_trashing)
        if result.errors:
            self.app.call_from_thread(self.app.notify, ". ".join(result.errors), severity="warning")
        elif result.moved:
            note = f"Moved {len(result.moved)} to {result.recovery}"
            self.app.call_from_thread(self.app.notify, note)
        self.post_message(self.Trashed(result, remaining))

    def _finish_trashing(self) -> None:
        self.trashing = False
        self._update_select_all()

    class Compare(Message):
        """Compare the open run with the highlighted one."""

        def __init__(self, run_id: str) -> None:
            super().__init__()
            self.run_id = run_id

    class Baseline(Message):
        """Analyse the open run again with the highlighted one as its baseline."""

        def __init__(self, run_id: str) -> None:
            super().__init__()
            self.run_id = run_id

    def _highlighted_id(self) -> str | None:
        """Return the id of the highlighted run, if any."""
        if self.highlighted is None:
            return None
        return self.get_option_at_index(self.highlighted).id

    def action_compare(self) -> None:
        """Post a request to compare the highlighted run with the open one."""
        run_id = self._highlighted_id()
        if run_id is not None:
            self.post_message(self.Compare(run_id))

    def action_baseline(self) -> None:
        """Post a request to use the highlighted run as the open run's baseline."""
        run_id = self._highlighted_id()
        if run_id is not None:
            self.post_message(self.Baseline(run_id))
