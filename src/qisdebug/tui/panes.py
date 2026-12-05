"""Resizing the terminal view's panes: drag handles between them, and the sizes they set.

A ``Divider`` is a one-cell bar between two panes. Dragging it with the
mouse posts ``Divider.Dragged`` with the pointer's screen position, and the
app turns that into a new size with :func:`width_left_of`,
:func:`width_right_of` or :func:`height_above`, each kept within limits so
no pane disappears.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import ClassVar, Literal

from rich.style import Style
from rich.text import Text
from textual.binding import Binding, BindingType
from textual.containers import VerticalScroll
from textual.events import Click, MouseDown, MouseMove, MouseUp
from textual.geometry import Region
from textual.message import Message
from textual.widget import Widget
from textual.widgets import Button, OptionList, Static

Edge = Literal["left", "right", "circuit"]
MIN_WIDTH = 24
MIN_HEIGHT = 4


class DialogButton(Button):
    """A compact dialog action with a full-width focus background."""

    BINDINGS: ClassVar[list[BindingType]] = [Binding("enter,space", "press", "Press", show=False)]
    DEFAULT_CSS = """
    DialogButton {
        width: 16; min-width: 16; height: 1; padding: 0 1;
        border: none !important; text-style: bold;
    }
    DialogButton.-style-default, DialogButton.-style-flat {
        background: $foreground 13%; color: $foreground;
    }
    DialogButton.-style-default:focus, DialogButton.-style-flat:focus {
        background: $primary 52%; color: $foreground; text-style: bold;
        background-tint: transparent;
    }
    DialogButton.-style-default:ansi, DialogButton.-style-flat:ansi {
        background: ansi_bright_black; color: ansi_bright_white;
    }
    DialogButton.-style-default:ansi:focus, DialogButton.-style-flat:ansi:focus {
        background: ansi_blue; color: ansi_bright_white;
    }
    """


class Pane(VerticalScroll):
    """A detail pane that scrolls with the mouse."""

    can_focus = False


class FindingsList(OptionList):
    """Finding rows can contain links to source lines."""

    async def on_click(self, event: Click) -> None:
        """Follow a link without selecting the finding at the clicked position."""
        if "@click" in event.style.meta:
            event.prevent_default()
            await self.broker_event("click", event)


class StatePane(Pane):
    """The state output can also take keyboard focus for scrolling."""

    can_focus = True
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("enter", "app.copy_pane('state')", "Copy state", show=False),
    ]

    def focus_on_click(self) -> bool:
        return False


class CopyAction(Static):
    """A clickable copy action that stays outside the pane's text selection."""

    ALLOW_SELECT = False
    can_focus = True
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("enter,space", "copy", "Copy", show=False),
    ]
    DEFAULT_CSS = """
    CopyAction { width: auto; height: 1; color: $text-primary; pointer: pointer; }
    CopyAction:focus { background: $primary 45%; color: $foreground; text-style: bold underline; }
    """

    def __init__(self, target: str) -> None:
        self.copy_command = f"app.copy_pane({target!r})"
        label = Text("⧉ copy", style=Style(meta={"@click": self.copy_command}))
        super().__init__(label, id=f"copy-{target}")
        self.display = False

    def focus_on_click(self) -> bool:
        return False

    async def action_copy(self) -> None:
        """Copy the pane when this control has keyboard focus."""
        await self.app.run_action(self.copy_command)


def focus_list(listed: OptionList) -> None:
    """Enter a tab's list with its first enabled entry highlighted."""
    if listed.highlighted is None:
        enabled = (
            index for index in range(listed.option_count)
            if not listed.get_option_at_index(index).disabled
        )
        listed.highlighted = next(enabled, None)
    listed.focus()


def cycle_focus(order: Sequence[Widget], current: Widget | None, direction: int) -> None:
    """Move between visible controls in either direction, wrapping at the ends."""
    available = [control for control in order if control.display and control.focusable]
    if available:
        start = -1 if direction > 0 else 0
        index = next((i for i, control in enumerate(available) if control is current), start)
        available[(index + direction) % len(available)].focus()


class Divider(Widget):
    """A bar between two panes that resizes them when dragged."""

    # A drag that starts here resizes; it must not start a text selection
    # that runs across the panes on either side.
    ALLOW_SELECT = False

    class Dragged(Message):
        """The divider ``edge`` was dragged to screen column ``x``, row ``y``."""

        def __init__(self, edge: Edge, x: int, y: int) -> None:
            super().__init__()
            self.edge = edge
            self.x = x
            self.y = y

    def __init__(self, edge: Edge, widget_id: str | None = None) -> None:
        classes = "divider horizontal" if edge == "circuit" else "divider"
        super().__init__(id=widget_id, classes=classes)
        self.edge: Edge = edge
        self.dragging = False

    def render(self) -> str:
        """Draw nothing: the bar is its background colour."""
        return ""

    def on_mouse_down(self, event: MouseDown) -> None:
        """Start dragging and keep the mouse until the button is released."""
        if event.button != 1:
            return
        self.dragging = True
        self.add_class("dragging")
        self.capture_mouse()
        event.stop()

    def on_mouse_move(self, event: MouseMove) -> None:
        """While dragging, report where the pointer is."""
        if self.dragging:
            self.post_message(self.Dragged(self.edge, event.screen_x, event.screen_y))

    def on_mouse_up(self, event: MouseUp) -> None:
        """Stop dragging."""
        self.dragging = False
        self.remove_class("dragging")
        self.release_mouse()
        event.stop()


def _clamp(value: int, low: int, high: int) -> int:
    """Return ``value`` kept within ``[low, high]`` (``low`` wins if they cross)."""
    return max(low, min(value, high))


def width_left_of(pane: Region, screen_width: int, x: int) -> int:
    """Return the left pane's width when its right edge is dragged to column ``x``."""
    return _clamp(x - pane.x, MIN_WIDTH, screen_width - 2 * MIN_WIDTH)


def width_right_of(pane: Region, screen_width: int, x: int) -> int:
    """Return the right pane's width when its left edge is dragged to column ``x``."""
    return _clamp(pane.right - x - 1, MIN_WIDTH, screen_width - 2 * MIN_WIDTH)


def height_above(pane: Region, column_height: int, y: int) -> int:
    """Return the circuit's height when the edge below it is dragged to row ``y``."""
    return _clamp(y - pane.y, MIN_HEIGHT, column_height - MIN_HEIGHT)


def nudged(width: int, step: int, screen_width: int) -> int:
    """Return a pane's width after a resize key: ``step`` columns wider (or narrower)."""
    return _clamp(width + step, MIN_WIDTH, screen_width - 2 * MIN_WIDTH)
