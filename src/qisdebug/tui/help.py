"""The terminal's keyboard shortcut popup."""

from __future__ import annotations

from typing import ClassVar

from rich.style import Style
from rich.table import Table
from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Vertical, VerticalScroll
from textual.events import Resize
from textual.screen import ModalScreen
from textual.widgets import Button, Label, Static

SHORTCUTS = (
    ("← / →", "Step through instructions"),
    ("↑ / ↓", "Jump between source lines"),
    ("[ / ]", "Jump between functions"),
    ("Home / End", "Start or end of the circuit"),
    ("Page Up / Down", "Scroll the source"),
    ("n / N", "Next or previous finding"),
    ("p / P", "Next or previous circuit"),
    ("1 / 2 / 3", "Findings, Coverage, or Runs"),
    ("Tab / Shift+Tab", "Focus a list or switch lists"),
    ("Enter", "Open the selected list item"),
    ("Esc", "Return the arrow keys to the circuit"),
    ("f", "Fold or unfold the current function"),
    ("d / z", "Toggle Qiskit's drawing or enlarge the circuit"),
    ("Shift+arrows", "Scroll the circuit"),
    ("< / > / − / +", "Resize the panes"),
    ("0", "Reset pane sizes"),
    ("r / o", "Rerun the script or open a newer run"),
    ("c", "Compare the selected finding's circuits or runs"),
    ("b", "Use the highlighted run as the baseline"),
    ("j", "Jump to the first difference between runs"),
    ("t", "Choose a color mode"),
    ("q", "Quit"),
)

QUICK_ACTIONS = (
    ("?", "Shortcuts", "app.show_shortcuts"),
    ("Ctrl+P", "Commands", "app.command_palette"),
    ("r", "Rerun", "app.rerun"),
    ("3", "Runs", "app.tab('runs')"),
    ("Tab", "Panels", "app.tab_key(1)"),
    ("t", "Color mode", "app.change_theme"),
    ("q", "Quit", "app.quit"),
)


class QuickActions(Static):
    """The primary shortcuts and click targets at the foot of the terminal."""

    ALLOW_SELECT = False
    DEFAULT_CSS = """
    QuickActions { height: auto; padding: 0 1; background: $panel; color: $foreground; }
    """

    def __init__(self, actions: tuple[tuple[str, str, str], ...] = QUICK_ACTIONS) -> None:
        super().__init__(id="quick-actions")
        self.actions = actions
        self.available_width = 0

    def on_resize(self, event: Resize) -> None:
        """Keep each shortcut together when the status bar needs another row."""
        width = event.size.width - 2
        if width <= 0 or self.available_width == width:
            return
        self.available_width = width
        text = Text()
        used = 0
        for key, label, action in self.actions:
            entry = Text.assemble((f"[{key}]", "bold cyan"), f" {label}")
            if used and used + len(entry) + 2 > width:
                text.append("\n")
                used = 0
            if used:
                text.append("  ")
                used += 2
            entry.stylize(Style(meta={"@click": action}))
            text.append_text(entry)
            used += len(entry)
        self.update(text)


class ShortcutsScreen(ModalScreen[None]):
    """Show the main window's keyboard shortcuts until dismissed."""

    AUTO_FOCUS = "#shortcuts-close"
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("escape,enter,question_mark", "close", "Close shortcuts", priority=True)
    ]
    DEFAULT_CSS = """
    ShortcutsScreen { align: center middle; background: $background 65%; }
    ShortcutsScreen Vertical {
        width: 72; max-width: 95%; height: auto; max-height: 90%;
        padding: 1 2; background: $panel; border: solid $primary;
    }
    ShortcutsScreen Label { text-style: bold; margin-bottom: 1; }
    ShortcutsScreen VerticalScroll { height: auto; max-height: 65vh; }
    ShortcutsScreen #shortcuts-close {
        height: 1; width: auto; min-width: 0; padding: 0 1; margin-top: 1;
        border: none; background: $primary 28%; color: $foreground;
    }
    """

    def __init__(self, shortcuts: tuple[tuple[str, str], ...] = SHORTCUTS) -> None:
        super().__init__()
        self.shortcuts = shortcuts

    def compose(self) -> ComposeResult:
        """Draw the scrollable shortcut list and a close button."""
        table = Table.grid(padding=(0, 2))
        table.add_column(style="bold", no_wrap=True)
        table.add_column()
        for key, description in self.shortcuts:
            table.add_row(key, description)
        with Vertical():
            yield Label("Keyboard shortcuts")
            with VerticalScroll():
                yield Static(table)
            yield Button("Close", id="shortcuts-close")

    def action_close(self) -> None:
        """Dismiss the popup."""
        self.dismiss()

    @on(Button.Pressed, "#shortcuts-close")
    def _close_button(self) -> None:
        self.action_close()
