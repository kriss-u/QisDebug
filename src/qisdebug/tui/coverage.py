"""The Coverage tab: every check by group, what it looks for, and the lines it examined.

Each check is one row (id, name, status). Enter or a click opens it to list
the source lines it examined; picking one of those posts
:class:`CoveragePane.GoTo`, and the app shows that line. The panel under the
list explains the highlighted check and how its status was reached.
"""

from __future__ import annotations

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.containers import Vertical, VerticalScroll
from textual.message import Message
from textual.widgets import OptionList, Static
from textual.widgets.option_list import Option

from ..core.model import Coverage
from ..core.viewer import CheckGroup, CheckRow
from . import views


class CoveragePane(Vertical):
    """The checks list and the explanation of the highlighted check."""

    can_focus = False
    COMPONENT_CLASSES = {"coverage--ok", "coverage--problem", "coverage--warning"}
    DEFAULT_CSS = """
    CoveragePane > .coverage--ok { color: $text-success; }
    CoveragePane > .coverage--problem { color: #f3a8b2; }
    CoveragePane > .coverage--warning { color: $text-warning; }
    CoveragePane:light > .coverage--ok { color: #134e2c; }
    CoveragePane:light > .coverage--problem { color: #842539; }
    CoveragePane:light > .coverage--warning { color: #603c00; }
    CoveragePane:ansi > .coverage--ok { color: ansi_bright_green; }
    CoveragePane:ansi > .coverage--warning { color: ansi_bright_yellow; }
    """

    class GoTo(Message):
        """Show ``file:line`` in the source: a line a check examined."""

        def __init__(self, file: str, line: int) -> None:
            super().__init__()
            self.file = file
            self.line = line

    def __init__(self) -> None:
        super().__init__(id="coverage-pane")
        self.groups: list[CheckGroup] = []
        self.coverage: Coverage | None = None
        self.opened: set[str] = set()
        self.show_files = False

    def compose(self) -> ComposeResult:
        """A list of checks over a scrolling explanation."""
        yield OptionList(id="coverage-list")
        with VerticalScroll(id="coverage-detail-box") as box:
            box.can_focus = False
            yield Static("", id="coverage-detail")

    def on_mount(self) -> None:
        """Refresh status colors when the app changes color modes."""
        self.watch(self.app, "theme", self._theme_changed, init=False)

    def _theme_changed(self) -> None:
        self.call_after_refresh(self._recolor_checks)

    def _recolor_checks(self) -> None:
        listed = self.query_one("#coverage-list", OptionList)
        for group in self.groups:
            for row in group.checks:
                listed.replace_option_prompt(f"check:{row.rule}", self._check_label(row))

    def _check_label(self, row: CheckRow) -> Text:
        kind = row.status.split(":", 1)[0].split(" ", 1)[0]
        component = f"coverage--{kind}"
        if component in self.COMPONENT_CLASSES:
            style = self.get_component_rich_style(component, partial=True)
        else:
            style = "dim" if kind in {"skipped", "n/a"} else ""
        opened = row.rule in self.opened
        label = Text("▼ " if opened else "▶ ")
        label.append(f"{row.rule:<3} ", style="bold")
        label.append_text(views.inline(row.title))
        label.append("\n    ")
        label.append_text(views.inline(row.status, style))
        if not opened:
            label.append("\n ")
        return label

    def show(self, coverage: Coverage, groups: list[CheckGroup], show_files: bool = False) -> None:
        """Show a run's checks; checks opened before stay open if the run still has them."""
        self.coverage, self.groups = coverage, groups
        self.show_files = show_files
        self._fill()
        self.query_one("#coverage-detail", Static).update(views.coverage_gaps(coverage))

    def _row(self, rule: str) -> CheckRow | None:
        """Return the row of check ``rule``."""
        rows = (row for group in self.groups for row in group.checks)
        return next((row for row in rows if row.rule == rule), None)

    def _fill(self) -> None:
        """Rebuild the list from the groups, with opened checks followed by their lines."""
        listed = self.query_one("#coverage-list", OptionList)
        highlighted = listed.highlighted
        listed.clear_options()
        options: list[Option] = []
        for group in self.groups:
            options.append(Option(views.group_heading(group.group), disabled=True))
            for row in sorted(group.checks, key=lambda check: views.rule_key(check.rule)):
                options.append(Option(self._check_label(row), id=f"check:{row.rule}"))
                if row.rule in self.opened:
                    if not row.places:
                        none = Text("      no lines to show\n ", style="dim")
                        options.append(Option(none, disabled=True))
                    for index, place in enumerate(row.places):
                        file, _, number = place.rpartition(":")
                        location = views.source_label(file, int(number), self.show_files)
                        line = Text(f"      Go to {location}", style=views.SOURCE_LINK_STYLE)
                        if index == len(row.places) - 1:
                            line.append("\n ")
                        # Several checks can examine the same line (S2-S5 the same
                        # measured circuit), so the id names the check too.
                        options.append(Option(line, id=f"at:{row.rule}|{place}"))
        listed.add_options(options)
        if highlighted is not None and highlighted < listed.option_count:
            listed.highlighted = highlighted

    @on(OptionList.OptionSelected, "#coverage-list")
    def _picked(self, event: OptionList.OptionSelected) -> None:
        """Open or close a check, or go to one of its lines."""
        option_id = event.option.id or ""
        if option_id.startswith("check:"):
            self.opened ^= {option_id.removeprefix("check:")}
            self._fill()
        elif option_id.startswith("at:"):
            place = option_id.removeprefix("at:").partition("|")[2]
            file, _, line = place.rpartition(":")
            if line.isdigit():
                self.post_message(self.GoTo(file, int(line)))

    @on(OptionList.OptionHighlighted, "#coverage-list")
    def _highlighted(self, event: OptionList.OptionHighlighted) -> None:
        """Explain the highlighted check, or the check a highlighted line belongs to."""
        option_id = event.option.id or ""
        rule = option_id.removeprefix("check:") if option_id.startswith("check:") else None
        row = self._row(rule) if rule else None
        detail = self.query_one("#coverage-detail", Static)
        if row is not None:
            detail.update(views.check_explanation(row))
        elif self.coverage is not None and not option_id.startswith("at:"):
            detail.update(views.coverage_gaps(self.coverage))
