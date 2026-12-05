"""The circuit pane: a drawing whose top rows stay put while its qubit rows scroll.

The pane shows rows the app draws (:mod:`.diagram` or Qiskit's text
drawing). The first ``pinned`` rows (the function names and the ``▼``
cursor marker) stay at the top; the rest scroll up and down under them with
the mouse wheel or Shift+↑ ↓. Sideways scrolling (Shift+wheel, a sideways
swipe, Shift+← →) is the app's job, because the diagram is drawn a window
of columns at a time with the qubit names at the start of every row, so the
names stay on the left wherever the window is.
"""

from __future__ import annotations

from typing import ClassVar

from rich.text import Text
from textual.binding import Binding, BindingType
from textual.events import (
    Click,
    MouseMove,
    MouseScrollDown,
    MouseScrollLeft,
    MouseScrollRight,
    MouseScrollUp,
    Resize,
)
from textual.geometry import Size
from textual.message import Message
from textual.strip import Strip
from textual.widget import Widget

from .diagram import GATE_STEP, ROWS_PER_QUBIT

SIDEWAYS_STEP = 4


class CircuitView(Widget):
    """Rows of a drawing, the first few pinned, the rest scrolled by ``top``."""

    # The diagram is copied whole with the "⧉ copy" in its head; a mouse
    # selection of box-drawing cells would copy a broken drawing.
    ALLOW_SELECT = False

    can_focus = False

    class Sideways(Message):
        """The reader scrolled sideways by ``columns`` (negative is left)."""

        def __init__(self, columns: int) -> None:
            super().__init__()
            self.columns = columns

    class Resized(Message):
        """The pane's width changed, so the drawing has to be fitted again."""

    class Picked(Message):
        """A click chose the state after a gate or folded group."""

        def __init__(self, circuit: CircuitView, upto: int) -> None:
            super().__init__()
            self.circuit = circuit
            self.upto = upto

        @property
        def control(self) -> CircuitView:
            """The circuit that sent the message."""
            return self.circuit

    def __init__(self, widget_id: str | None = None) -> None:
        super().__init__(id=widget_id)
        self.pinned: list[Text] = []
        self.body: list[Text] = []
        self.top = 0
        self.width_seen: int | None = None
        self.can_pick = True

    def show(self, rows: list[Text], pinned: int = 0) -> None:
        """Show ``rows``, the first ``pinned`` of them fixed; the scroll position is kept."""
        self.pinned, self.body = rows[:pinned], rows[pinned:]
        self.top = min(self.top, self.max_top())
        self.refresh(layout=True)

    def message(self, text: Text) -> None:
        """Show one line of text in place of a drawing, scrolled to the top."""
        self.top = 0
        self.show([text])

    def max_top(self) -> int:
        """Return the furthest the body can scroll down and still fill the pane."""
        room = max(self.size.height - len(self.pinned), 1)
        return max(len(self.body) - room, 0)

    def scroll_rows(self, rows: int) -> None:
        """Scroll the body ``rows`` down (up when negative), within its ends."""
        self.top = min(max(self.top + rows, 0), self.max_top())
        self.refresh()

    def get_content_height(self, container: Size, viewport: Size, width: int) -> int:
        """Ask for every row; the pane's maximum height cuts it down, and the rest scrolls."""
        return len(self.pinned) + len(self.body)

    def plain_text(self) -> str:
        """Return every row of the drawing as plain text, scrolled into view or not."""
        return "\n".join(row.plain.rstrip() for row in self.pinned + self.body)

    def render_line(self, y: int) -> Strip:
        """Return row ``y``: a pinned row, or a body row ``top`` rows down."""
        width = self.size.width
        base_style = self.rich_style
        if y < len(self.pinned):
            row = self.pinned[y]
        elif 0 <= self.top + y - len(self.pinned) < len(self.body):
            row = self.body[self.top + y - len(self.pinned)]
        else:
            return Strip.blank(width, base_style)
        row = row.copy()
        row.no_wrap, row.overflow = True, "crop"
        strip = Strip(list(row.render(self.app.console))).apply_style(base_style)
        return strip.crop_extend(0, width, base_style)

    def on_resize(self, event: Resize) -> None:
        """Ask for a new drawing when the width changes; a new height only rescrolls."""
        if event.size.width != self.width_seen:
            self.width_seen = event.size.width
            self.post_message(self.Resized())
        self.top = min(self.top, self.max_top())

    def on_click(self, event: Click) -> None:
        """Select the instruction drawn at the clicked cell."""
        upto = event.style.meta.get(GATE_STEP)
        if event.button == 1 and self.can_pick and upto is not None:
            self.post_message(self.Picked(self, upto))

    def on_mouse_move(self, event: MouseMove) -> None:
        """Use the action pointer over a selectable gate."""
        over_gate = self.can_pick and GATE_STEP in event.style.meta
        self.styles.pointer = "pointer" if over_gate else "default"

    def on_mouse_scroll_down(self, event: MouseScrollDown) -> None:
        """Scroll down, or right with Shift held."""
        self._wheel(event.shift, 1)
        event.stop()

    def on_mouse_scroll_up(self, event: MouseScrollUp) -> None:
        """Scroll up, or left with Shift held."""
        self._wheel(event.shift, -1)
        event.stop()

    def on_mouse_scroll_right(self, event: MouseScrollRight) -> None:
        """Scroll right (a sideways swipe)."""
        self.post_message(self.Sideways(SIDEWAYS_STEP))
        event.stop()

    def on_mouse_scroll_left(self, event: MouseScrollLeft) -> None:
        """Scroll left (a sideways swipe)."""
        self.post_message(self.Sideways(-SIDEWAYS_STEP))
        event.stop()

    def _wheel(self, sideways: bool, direction: int) -> None:
        """Turn a wheel step into a sideways or an up-down scroll."""
        if sideways:
            self.post_message(self.Sideways(direction * SIDEWAYS_STEP))
        else:
            self.scroll_rows(direction * ROWS_PER_QUBIT)


class SteppingCircuitView(CircuitView):
    """The main diagram accepts keyboard focus and scrolls vertically with the arrow keys."""

    can_focus = True
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("up", f"scroll_rows(-{ROWS_PER_QUBIT})", show=False),
        Binding("down", f"scroll_rows({ROWS_PER_QUBIT})", show=False),
        Binding("enter", "app.copy_pane('circuit')", "Copy circuit", show=False),
    ]

    def focus_on_click(self) -> bool:
        return False

    def action_scroll_rows(self, rows: int) -> None:
        """Scroll the diagram while leaving the debugger cursor in place."""
        self.scroll_rows(rows)
