"""The source pane: the script's lines, with the cursor's line and findings' lines marked.

It draws one line at a time, so long files stay fast. The wheel scrolls
the file. The arrow keys and a click on an actionable line move the cursor.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import ClassVar

from pydantic import BaseModel, Field
from rich.segment import Segment
from rich.style import Style
from rich.syntax import Syntax
from rich.text import Text
from textual.binding import Binding, BindingType
from textual.events import Click
from textual.geometry import Offset, Size
from textual.message import Message
from textual.scroll_view import ScrollView
from textual.selection import Selection
from textual.strip import Strip
from textual.widgets import Tab, Tabs

from ..core.query import SourceExcerpt, SourceLine

DARK_LINES = {
    "problem": Style(color="#e6edf3", bgcolor="#3e1c1c"),
    "warning": Style(color="#e6edf3", bgcolor="#3b3112"),
    "cursor": Style(bgcolor="#234a7d"),
    "shown": Style(bgcolor="#33373d"),
}
LIGHT_LINES = {
    "problem": Style(color="#1c2027", bgcolor="#f6d7d6"),
    "warning": Style(color="#1c2027", bgcolor="#f7e6b4"),
    "cursor": Style(bgcolor="#cde0fc"),
    "shown": Style(bgcolor="#d6dae1"),
}
SOURCE_MARKERS = {"instruction": ("⊡", "Gate", "cyan"), "measurement": ("◴", "Measurement", "")}
GUTTER = 8


def _code_selection(selection: Selection) -> Selection:
    """Treat endpoints in the gutter as the start of their code lines."""
    start, end = selection
    if start is not None and start.x < 0:
        start = Offset(0, start.y)
    if end is not None and end.x < 0:
        end = Offset(0, end.y)
    return Selection(start, end)


class SourceTabs(Tabs):
    """Scrollable file tabs for a run with more than one source file."""

    def __init__(self) -> None:
        super().__init__(id="source-files")
        self.files: tuple[str, ...] = ()

    async def show_files(self, files: list[str]) -> None:
        """Rebuild the strip when the files in the open run change."""
        entries = tuple(files)
        if entries == self.files:
            return
        self.files = entries
        self.display = len(files) > 1
        with self.prevent(Tabs.TabActivated):
            await self.clear()
            if self.display:
                names = Counter(Path(path).name for path in files)
                for index, path in enumerate(files):
                    name = Path(path).name
                    label = Text(name if names[name] == 1 else path)
                    await self.add_tab(Tab(label, id=f"source-file-{index}"))

    def select_file(self, file: str) -> None:
        """Follow a source jump and let Tabs bring the active file into view."""
        if self.display and file in self.files:
            with self.prevent(Tabs.TabActivated):
                self.active = f"source-file-{self.files.index(file)}"

    @property
    def selected_file(self) -> str | None:
        """The path represented by the active tab."""
        return self.files[int(self.active.removeprefix("source-file-"))] if self.active else None


class Marks(BaseModel):
    """What the source pane highlights: findings by line, the selected one, and the cursor."""

    findings: dict[int, str] = Field(default_factory=dict)
    selected: int | None = None
    cursor: int | None = None
    shown: int | None = None


class SourceView(ScrollView):
    """A source file with a gutter, drawn a line at a time so long files stay fast.

    Use Tab to focus the pane for keyboard navigation. Clicking a line can
    move the debugger cursor without changing the pane's keyboard focus.
    """

    can_focus = True
    BINDINGS: ClassVar[list[BindingType]] = [
        Binding("up", "app.line(-1)", "Previous source line", show=False),
        Binding("down", "app.line(1)", "Next source line", show=False),
    ]

    def focus_on_click(self) -> bool:
        return False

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
        self.instruction_kinds: dict[int, list[str]] = {}
        self.notice = "No source recorded."

    def show(
        self, file: str | None, excerpt: SourceExcerpt | None, notice: str = "",
        instruction_kinds: dict[int, list[str]] | None = None,
    ) -> None:
        """Show ``excerpt`` of ``file``, or ``notice`` when there is nothing to show."""
        self.file, self.excerpt, self.notice = file, excerpt, notice
        self.instruction_kinds = instruction_kinds or {}
        width = max((len(line.text) for line in excerpt.lines), default=0) if excerpt else 0
        self.virtual_size = Size(width + GUTTER + 1, len(excerpt.lines) if excerpt else 1)
        self._highlight()

    def on_mount(self) -> None:
        """Update the syntax colors when the app changes theme."""
        self.watch(self.app, "theme", self._highlight, init=False)

    def _highlight(self) -> None:
        excerpt = self.excerpt
        self.highlighted = []
        if excerpt is not None:
            code = "\n".join(line.text for line in excerpt.lines)
            theme = "ansi_dark" if self.app.current_theme.dark else "ansi_light"
            rendered = Syntax(code, "python", theme=theme).highlight(code)
            lines = rendered.split("\n", allow_blank=True)
            self.highlighted = list(lines)[: len(excerpt.lines)]
        self.refresh()

    def caption(self, show_title: bool) -> Text:
        """Return the source header and any notice about the visible file."""
        head = Text("Source", style="bold") if show_title else Text()
        if self.excerpt is not None:
            if self.excerpt.changed_since_run:
                head.append(("  " if head else "") + "Changed since recording", style="yellow")
            if self.excerpt.missing:
                head.append(("  " if head else "") + "Source unavailable", style="yellow")
        return head

    def mark(
        self,
        findings: dict[int, str],
        selected: int | None,
        cursor_line: int | None,
        focus: int | None,
    ) -> None:
        """Colour every finding's line by severity, the selected one brighter, and mark the cursor.

        ``findings`` maps a line in this file to the worst severity reported
        on it. Then ``focus`` is scrolled into the middle.
        """
        self.marks = Marks(findings=findings, selected=selected, cursor=cursor_line)
        if focus is not None:
            self.scroll_to(y=max(focus - 1 - self.size.height // 2, 0), animate=False)
        self.refresh()

    def render_line(self, y: int) -> Strip:
        """Return row ``y`` of the view: gutter, line number and highlighted code.

        The gutter stays put while the code scrolls sideways. Its offsets
        precede the code, so a drag from the gutter starts at column zero.
        """
        width = self.size.width
        base_style = self.rich_style
        if self.excerpt is None:
            if y == 0:
                notice = Strip([Segment(self.notice, base_style + Style(dim=True))])
                return notice.crop_extend(0, width, base_style)
            return Strip.blank(width, base_style)
        scroll = self.scroll_offset
        index = scroll.y + y
        if index >= len(self.excerpt.lines):
            return Strip.blank(width, base_style)
        line = self.excerpt.lines[index]
        styles = DARK_LINES if self.app.current_theme.dark else LIGHT_LINES
        gutter_style = styles.get(self.marks.findings.get(line.number, ""), base_style)
        gutter = self._gutter(line, gutter_style)
        gutter = gutter.apply_offsets(-gutter.cell_length, index)
        selection = self.text_selection
        span = _code_selection(selection).get_span(index) if selection else None
        if span is not None and span[0] == span[1]:
            span = None
        if span is not None:
            code_style = base_style
        elif line.number in (self.marks.cursor, self.marks.selected):
            code_style = styles["cursor"]
        elif line.number == self.marks.shown:
            code_style = styles["shown"]
        else:
            code_style = gutter_style
        code = self._code(index, scroll.x, width - gutter.cell_length, span, styles["cursor"])
        return Strip.join([gutter, code.apply_style(base_style + code_style)])

    def _gutter(self, line: SourceLine, style: Style) -> Strip:
        """Return the instruction markers and line number in the fixed gutter."""
        kinds = self.instruction_kinds.get(line.number, [])
        gutter = Text()
        for kind, (icon, _, color) in SOURCE_MARKERS.items():
            gutter.append(icon if kind in kinds else " ", style=color)
        gutter.append(
            f" {line.number:>4}│", style="bold" if line.number in self.marks.findings else "dim"
        )
        return Strip(list(gutter.render(self.app.console))).apply_style(self.rich_style + style)

    def _code(
        self, index: int, scroll_x: int, room: int, span: tuple[int, int] | None,
        selection_style: Style,
    ) -> Strip:
        """Return line ``index``'s code, scrolled, with its selection shaded and offsets set."""
        if index < len(self.highlighted):
            code = self.highlighted[index].copy()
        else:
            code = Text(self.excerpt.lines[index].text if self.excerpt else "")
        code.no_wrap = True
        padding_style = None
        if span is not None:
            start, end = span
            if end == -1:
                # The drag crossed the newline, so the highlight continues
                # across the visible space after the code.
                code.pad_right(max(start - len(code), 0))
                end = len(code)
                padding_style = selection_style
            code.stylize(selection_style, start, end)
        strip = Strip(list(code.render(self.app.console)))
        strip = strip.crop_extend(scroll_x, scroll_x + max(room, 0), padding_style)
        return strip.apply_offsets(scroll_x, index)

    def get_selection(self, selection: Selection) -> tuple[str, str] | None:
        """Return the selected code, without the gutter, for copying."""
        if self.excerpt is None:
            return None
        selection = _code_selection(selection)
        text = selection.extract("\n".join(line.text for line in self.excerpt.lines))
        if selection.end is not None and selection.end.x == 0:
            text = text.removesuffix("\n")
        return text, "\n"

    def selection_updated(self, selection: Selection | None) -> None:
        """Redraw so the selection's shading follows the mouse."""
        self.refresh()

    def clickable(self) -> list[int]:
        """Return the lines a click (or ↑ ↓) can go to, in order."""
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
