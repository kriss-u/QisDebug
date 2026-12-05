"""Mouse selection in the terminal source pane."""

import asyncio

import pytest
from textual.app import App, ComposeResult

from qisdebug.core.query import SourceExcerpt, SourceLine
from qisdebug.tui.appearance import DARK_THEME, LIGHT_THEME
from qisdebug.tui.source import GUTTER, SourceView


class _SourceApp(App[None]):
    """Render a source pane with room beyond its longest line."""

    def compose(self) -> ComposeResult:
        yield SourceView()


@pytest.mark.parametrize("theme", [LIGHT_THEME.name, DARK_THEME.name])
def test_source_selection_fills_only_the_dragged_range(
    theme: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A drag uses one shade and fills trailing space only across newlines."""
    monkeypatch.delenv("NO_COLOR", raising=False)
    app = _SourceApp()
    app.register_theme(DARK_THEME)
    app.register_theme(LIGHT_THEME)
    app.theme = theme
    first, last = "circuit.h(0)", "circuit.cx(0, 1)"
    excerpt = SourceExcerpt(file="example.py", line=1, lines=[
        SourceLine(number=1, text=first),
        SourceLine(number=2, text=""),
        SourceLine(number=3, text=last),
    ])

    async def check() -> None:
        async with app.run_test(size=(48, 10)) as pilot:
            source = app.query_one(SourceView)
            source.show(excerpt.file, excerpt)
            source.mark({1: "warning", 3: "problem"}, None, 1, None)
            await pilot.pause()

            def background(column: int, row: int) -> object:
                return app.screen.get_style_at(GUTTER + column, row).bgcolor

            highlight = background(0, 0)
            plain = background(0, 1)
            warning = background(-2, 0)
            problem = background(-2, 2)
            assert highlight != plain
            await pilot.mouse_down(source, offset=(GUTTER + 2, 0))
            await pilot.hover(source, offset=(GUTTER + 5, 0))
            assert [background(x, 0) for x in range(8)] == (
                [plain] * 2 + [highlight] * 4 + [plain] * 2
            )

            await pilot.hover(source, offset=(GUTTER + len(first) + 4, 0))
            assert background(len(first) - 1, 0) == highlight
            assert background(len(first), 0) == plain

            await pilot.hover(source, offset=(GUTTER + 4, 2))
            edge = source.content_region.width - GUTTER - 1
            assert background(1, 0) == plain
            assert background(2, 0) == background(edge, 0) == highlight
            assert background(0, 1) == background(edge, 1) == highlight
            assert background(0, 2) == background(4, 2) == highlight
            assert background(5, 2) == background(edge, 2) == plain
            assert background(-2, 0) == warning and background(-2, 2) == problem
            await pilot.mouse_up(source, offset=(GUTTER + 4, 2))
            assert app.screen.get_selected_text() == f"{first[2:]}\n\n{last[:5]}"
            await pilot.click(source, offset=(GUTTER, 2))
            assert background(0, 0) == highlight

    asyncio.run(check())


def test_source_selection_reaches_the_start_from_the_gutter() -> None:
    """Both drag directions treat the line numbers and separator as column zero."""
    app = _SourceApp()
    first, second = "    circuit.h(0)", "    circuit.x(1)"
    excerpt = SourceExcerpt(file="example.py", line=1, lines=[
        SourceLine(number=1, text=first),
        SourceLine(number=2, text=second),
    ])

    async def check() -> None:
        async with app.run_test(size=(48, 10)) as pilot:
            source = app.query_one(SourceView)
            source.show(excerpt.file, excerpt)
            await pilot.pause()

            for start in (GUTTER - 2, GUTTER - 1, GUTTER):
                await pilot.mouse_down(source, offset=(start, 0))
                await pilot.hover(source, offset=(GUTTER + 10, 0))
                await pilot.mouse_up(source, offset=(GUTTER + 10, 0))
                assert app.screen.get_selected_text() == first[:11]

            await pilot.mouse_down(source, offset=(GUTTER + 8, 1))
            await pilot.hover(source, offset=(GUTTER - 1, 0))
            await pilot.mouse_up(source, offset=(GUTTER - 1, 0))
            assert app.screen.get_selected_text() == f"{first}\n{second[:9]}"

            await pilot.mouse_down(source, offset=(GUTTER + 4, 0))
            await pilot.hover(source, offset=(GUTTER - 1, 1))
            await pilot.mouse_up(source, offset=(GUTTER - 1, 1))
            assert app.screen.get_selected_text() == first[4:]

    asyncio.run(check())
