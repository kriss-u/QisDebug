"""Resizing the terminal view's panes: drag handles between them, and the sizes they set.

A ``Divider`` is a one-cell bar between two panes. Dragging it with the
mouse posts ``Divider.Dragged`` with the pointer's screen position, and the
app turns that into a new size with :func:`width_left_of`,
:func:`width_right_of` or :func:`height_above`, each kept within limits so
no pane disappears.
"""

from __future__ import annotations

from typing import Literal

from rich.style import Style
from rich.text import Text
from textual.containers import VerticalScroll
from textual.events import MouseDown, MouseMove, MouseUp
from textual.geometry import Region
from textual.message import Message
from textual.widget import Widget
from textual.widgets import Static

Edge = Literal["left", "right", "circuit"]
MIN_WIDTH = 24
MIN_HEIGHT = 4


class Pane(VerticalScroll):
    """A detail pane that scrolls with the mouse."""

    can_focus = False


class StatePane(Pane):
    """The state output can also take keyboard focus for scrolling."""

    can_focus = True

    def focus_on_click(self) -> bool:
        return False


class CopyAction(Static):
    """A clickable copy action that stays outside the pane's text selection."""

    ALLOW_SELECT = False
    DEFAULT_CSS = "CopyAction { width: auto; height: 1; pointer: pointer; }"

    def __init__(self, target: str) -> None:
        action = {"@click": f"app.copy_pane({target!r})"}
        label = Text("⧉ copy", style=Style(color="cyan", meta=action))
        super().__init__(label, id=f"copy-{target}")
        self.display = False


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
