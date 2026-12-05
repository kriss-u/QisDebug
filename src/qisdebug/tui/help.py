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

from .panes import DialogButton

SHORTCUT_GROUPS = (
    ("Panes", (
        ("Tab / Shift+Tab", "Next or previous control"),
        ("1 / 2 / 3", "Findings, Coverage, or Runs"),
        ("Enter", "Open a tab or list item, or copy the circuit or state"),
        ("Esc", "Return the arrow keys to the debugger cursor"),
        ("< / > / - / =", "Resize the panes (+ also widens the right pane)"),
        ("0", "Reset pane sizes"),
    )),
    ("Source and circuit", (
        ("← / →", "Step through instructions from the cursor or diagram"),
        ("↑ / ↓", "Jump between source lines or scroll the focused pane"),
        ("[ / ]", "Jump between functions"),
        ("Home / End", "Start or end of the circuit from the cursor or diagram"),
        ("Page Up / Down", "Page through source or state"),
        ("Shift+arrows", "Scroll the circuit"),
        ("p / P", "Next or previous circuit"),
        ("f", "Fold or unfold the current function"),
        ("Shift+F", "Fold or unfold all groups in the circuit"),
        ("d / z", "Toggle Qiskit's drawing or enlarge the circuit"),
    )),
    ("Findings and runs", (
        ("n / N", "Next or previous finding"),
        ("r / o", "Rerun the script or open a newer run"),
        ("c", "Compare circuits or the highlighted run"),
        ("Shift+C", "Choose a circuit to compare with the current one"),
        ("b", "Use the highlighted run as the baseline"),
        ("j", "Jump to the first difference between runs"),
    )),
    ("Application", (
        ("t", "Choose a color mode"),
        ("Ctrl+P", "Open Commands"),
        ("?", "Open Shortcuts"),
        ("q", "Quit"),
    )),
)

FooterAction = tuple[str, str, str | None]
PANE_ACTIONS = (
    ("Tab", "Next control", "app.tab_key(1)"),
    ("<>-=", "Resize", None),
    ("f", "Fold/unfold", "app.fold"),
    ("F", "Fold/unfold all", "app.fold(True)"),
    ("r", "Rerun", "app.rerun"),
    ("t", "Color mode", "app.change_theme"),
    ("q", "Quit", "app.quit"),
)
HELP_ACTIONS = (
    ("Ctrl+P", "Commands", "app.command_palette"),
    ("?", "Shortcuts", "app.show_shortcuts"),
)
RESIZE_ACTIONS = {
    "<": "app.resize('left', -4)", ">": "app.resize('left', 4)",
    "-": "app.resize('right', -4)", "=": "app.resize('right', 4)",
}


def _action_text(key: str, label: str, action: str | None, key_style: Style) -> Text:
    if action is not None:
        text = Text.assemble((f"[{key}]", key_style), f" {label}")
        text.stylize(Style(meta={"@click": action}))
        return text
    text = Text()
    text.append("[", style=key_style)
    for character in key:
        text.append(character, style=key_style + Style(meta={"@click": RESIZE_ACTIONS[character]}))
    text.append("]", style=key_style)
    text.append(f" {label}")
    return text


def _action_rows(actions: tuple[FooterAction, ...], width: int, key_style: Style) -> list[Text]:
    rows: list[Text] = []
    for key, label, action in actions:
        entry = _action_text(key, label, action, key_style)
        if not rows or len(rows[-1]) + len(entry) + 2 > width:
            rows.append(entry)
        else:
            rows[-1].append("  ")
            rows[-1].append_text(entry)
    return rows


class QuickActions(Static):
    """The primary shortcuts and click targets at the foot of the terminal."""

    ALLOW_SELECT = False
    COMPONENT_CLASSES = {"quick-actions--key"}
    DEFAULT_CSS = """
    QuickActions { height: auto; padding: 0 1; background: $primary 22%; color: $foreground; }
    QuickActions > .quick-actions--key { color: $text-primary; text-style: bold; }
    QuickActions:light > .quick-actions--key { color: $primary; }
    QuickActions:ansi { background: ansi_blue; color: ansi_bright_white; }
    QuickActions:ansi > .quick-actions--key { color: ansi_bright_cyan; }
    """

    def __init__(
        self, actions: tuple[FooterAction, ...] = PANE_ACTIONS,
        help_actions: tuple[FooterAction, ...] = HELP_ACTIONS,
    ) -> None:
        super().__init__(id="quick-actions")
        self.auto_links = False
        self.actions = actions
        self.help_actions = help_actions
        self.available_width = 0

    def on_mount(self) -> None:
        """Refresh the rendered keys when the app changes color modes."""
        self.watch(self.app, "theme", self._theme_changed, init=False)

    def _theme_changed(self) -> None:
        self.call_after_refresh(self._render_actions)

    def on_resize(self, event: Resize) -> None:
        """Keep each shortcut together when the status bar needs another row."""
        width = event.size.width - 2
        if width <= 0 or self.available_width == width:
            return
        self.available_width = width
        self._render_actions()

    def _render_actions(self) -> None:
        width = self.available_width
        if width <= 0:
            return
        key_style = self.get_component_rich_style("quick-actions--key", partial=True)
        left = _action_rows(self.actions, width, key_style)
        right = _action_rows(self.help_actions, width, key_style)
        if left and right and len(left[-1]) + len(right[0]) + 4 <= width:
            last = left[-1]
            first = right.pop(0)
            last.append(" " * (width - len(last) - len(first)))
            last.append_text(first)
        for line in right:
            line.pad_left(max(width - len(line), 0))
        self.update(Text("\n").join([*left, *right]))


class ShortcutsScreen(ModalScreen[None]):
    """Show the main window's keyboard shortcuts until dismissed."""

    AUTO_FOCUS = "VerticalScroll"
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
        width: auto; min-width: 0; padding: 0 1; margin-top: 1;
    }
    """

    def __init__(self, shortcuts: tuple[tuple[str, str], ...] | None = None) -> None:
        super().__init__()
        self.groups = (("", shortcuts),) if shortcuts is not None else SHORTCUT_GROUPS

    def compose(self) -> ComposeResult:
        """Draw the scrollable shortcut list and a close button."""
        table = Table.grid(padding=(0, 2))
        table.add_column(style="bold", no_wrap=True)
        table.add_column()
        for index, (group, shortcuts) in enumerate(self.groups):
            if group:
                if index:
                    table.add_row()
                table.add_row(Text(group, style="bold cyan"), "")
            for key, description in shortcuts:
                table.add_row(key, description)
        with Vertical():
            yield Label("Keyboard shortcuts")
            with VerticalScroll():
                yield Static(table)
            yield DialogButton("Close", id="shortcuts-close")

    def action_close(self) -> None:
        """Dismiss the popup."""
        self.dismiss()

    @on(Button.Pressed, "#shortcuts-close")
    def _close_button(self) -> None:
        self.action_close()
