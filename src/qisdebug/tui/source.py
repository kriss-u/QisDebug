"""The source pane: the script's lines, with the cursor's line and findings' lines marked.

It draws one line at a time, so long files stay fast. It never takes the
keyboard (the arrow keys move the cursor, not the view); the mouse wheel
scrolls it, and a click on a line that added instructions or has a finding
moves the cursor there.
"""

from __future__ import annotations

from pydantic import BaseModel, Field
from rich.style import Style
from rich.syntax import Syntax
from rich.text import Text
from textual.events import Click
from textual.geometry import Size
from textual.message import Message
from textual.scroll_view import ScrollView
from textual.selection import Selection
from textual.strip import Strip

from ..core.query import SourceExcerpt, SourceLine

LINE_STYLES = {
    "problem": Style(bgcolor="#3e1c1c"),
    "warning": Style(bgcolor="#3b3112"),
}
CURSOR_LINE = Style(bgcolor="#234a7d", bold=True)
SHOWN_LINE = Style(bgcolor="#33373d")
CURSOR_MARK = "▶ "
GUTTER = 7


class Marks(BaseModel):
    """What the source pane highlights: findings by line, the selected one, and the cursor."""

    findings: dict[int, str] = Field(default_factory=dict)
    selected: int | None = None
    cursor: int | None = None
    shown: int | None = None


class SourceView(ScrollView):
    """A source file with a gutter, drawn a line at a time so long files stay fast.

    It never takes the keyboard (the arrow keys move the cursor, not the
    view); the mouse wheel scrolls it, and a click on a line that added
    instructions or has a finding moves the cursor there.
    """

    can_focus = False

    class Picked(Message):
        """A line that added instructions, or has a finding, was clicked."""

        def __init__(self, file: str, line: int) -> None:
            super().__init__()
            self.file = file
            self.line = line

    def __init__(self, widget_id: str | None = None) -> None:
        super().__init__(id=widget_id)
        self.file: str | None = None
        self.excerpt: SourceExcerpt | None = None
        self.highlighted: list[Text] = []
        self.marks = Marks()
        self.notice = "No source recorded."

    def show(self, file: str | None, excerpt: SourceExcerpt | None, notice: str = "") -> None:
        """Show ``excerpt`` of ``file``, or ``notice`` when there is nothing to show."""
        self.file, self.excerpt, self.notice = file, excerpt, notice
        self.highlighted = []
        if excerpt is not None:
            code = "\n".join(line.text for line in excerpt.lines)
            lines = Syntax(code, "python", theme="ansi_dark").highlight(code).split(
                "\n", allow_blank=True
            )
            self.highlighted = list(lines)[: len(excerpt.lines)]
        width = max((len(line.text) for line in excerpt.lines), default=0) if excerpt else 0
        self.virtual_size = Size(width + GUTTER + 1, len(excerpt.lines) if excerpt else 1)
        self.refresh()

    def mark(
        self,
        findings: dict[int, str],
        selected: int | None,
        cursor_line: int | None,
        focus: int | None,
    ) -> None:
        """Colour every finding's line by severity, the selected one brighter, and mark the cursor.

        ``findings`` maps a line in this file to the worst severity reported
        on it. The cursor's line gets ``▶`` in the gutter; it is shaded blue
        only when no finding is on it, so a finding's colour always shows.
        Then ``focus`` is scrolled into the middle.
        """
        self.marks = Marks(findings=findings, selected=selected, cursor=cursor_line)
        if focus is not None:
            self.scroll_to(y=max(focus - 1 - self.size.height // 2, 0), animate=False)
        self.refresh()

    def render_line(self, y: int) -> Strip:
        """Return row ``y`` of the view: gutter, line number and highlighted code.

        The gutter stays put while the code scrolls sideways, and only the
        code's cells carry text offsets, so a mouse selection copies code
        without line numbers.
        """
        width = self.size.width
        if self.excerpt is None:
            text = Text(self.notice if y == 0 else "", style="dim")
            return Strip(list(text.render(self.app.console))).extend_cell_length(width)
        scroll_x, scroll_y = self.scroll_offset
        index = scroll_y + y
        if index >= len(self.excerpt.lines):
            return Strip.blank(width)
        line = self.excerpt.lines[index]
        strip = Strip.join([self._gutter(line), self._code(index, scroll_x, width - GUTTER)])
        severity = self.marks.findings.get(line.number)
        if line.number == self.marks.cursor:
            strip = strip.apply_style(CURSOR_LINE)
        elif severity is not None:
            strip = strip.apply_style(LINE_STYLES.get(severity, LINE_STYLES["warning"]))
        elif line.number == self.marks.shown:
            strip = strip.apply_style(SHOWN_LINE)
        return strip

    def _gutter(self, line: SourceLine) -> Strip:
        """Return the fixed gutter: the cursor mark or a dot, and the line number."""
        if line.number == self.marks.cursor:
            gutter = Text(CURSOR_MARK, style="bold cyan")
        else:
            gutter = Text("● " if line.marked else "  ", style="cyan")
        gutter.append(f"{line.number:>4} ", style="dim")
        return Strip(list(gutter.render(self.app.console))).extend_cell_length(GUTTER)

    def _code(self, index: int, scroll_x: int, room: int) -> Strip:
        """Return line ``index``'s code, scrolled, with its selection shaded and offsets set."""
        if index < len(self.highlighted):
            code = self.highlighted[index].copy()
        else:
            code = Text(self.excerpt.lines[index].text if self.excerpt else "")
        code.no_wrap = True
        span = self.text_selection.get_span(index) if self.text_selection else None
        if span is not None:
            start, end = span
            selected = self.screen.get_component_rich_style("screen--selection")
            code.stylize(selected, start, len(code) if end == -1 else end)
        strip = Strip(list(code.render(self.app.console)))
        strip = strip.crop_extend(scroll_x, scroll_x + max(room, 0), None)
        return strip.apply_offsets(scroll_x, index)

    def get_selection(self, selection: Selection) -> tuple[str, str] | None:
        """Return the selected code, without the gutter, for copying."""
        if self.excerpt is None:
            return None
        return selection.extract("\n".join(line.text for line in self.excerpt.lines)), "\n"

    def selection_updated(self, selection: Selection | None) -> None:
        """Redraw so the selection's shading follows the mouse."""
        self.refresh()

    def clickable(self) -> list[int]:
        """Return the lines a click (or ↑ ↓) can go to: dotted lines and finding lines, in order."""
        if self.excerpt is None:
            return []
        return [
            line.number
            for line in self.excerpt.lines
            if line.marked or line.number in self.marks.findings
        ]

    def on_click(self, event: Click) -> None:
        """Ask the app to move the cursor to a clicked line that built gates or has a finding."""
        offset = event.get_content_offset(self)
        if self.excerpt is None or self.file is None or offset is None:
            return
        index = self.scroll_offset.y + offset.y
        if 0 <= index < len(self.excerpt.lines):
            line = self.excerpt.lines[index]
            if line.marked or line.number in self.marks.findings:
                self.post_message(self.Picked(self.file, line.number))
