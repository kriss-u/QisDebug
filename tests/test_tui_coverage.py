"""Coverage warning contrast under the terminal's row highlight."""

import asyncio
from pathlib import Path

import pytest
from rich.color import Color
from rich.style import Style
from textual.app import App, ComposeResult
from textual.containers import Vertical
from textual.widgets import OptionList

from qisdebug.core.model import Coverage
from qisdebug.core.viewer import grouped_checks
from qisdebug.tui.appearance import DARK_THEME, LIGHT_THEME
from qisdebug.tui.coverage import CoveragePane


class _CoverageApp(App[None]):
    """Render the production list styles in a standalone pane."""

    CSS_PATH = Path(__file__).resolve().parents[1] / "src/qisdebug/tui/app.tcss"

    def compose(self) -> ComposeResult:
        with Vertical(id="tabs"):
            yield CoveragePane()


def _luminance(color: Color) -> float:
    red, green, blue = (
        value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4
        for value in color.get_truecolor().normalized
    )
    return red * 0.2126 + green * 0.7152 + blue * 0.0722


def _contrast(style: Style) -> float:
    assert style.color is not None and style.bgcolor is not None
    low, high = sorted((_luminance(style.color), _luminance(style.bgcolor)))
    return (high + 0.05) / (low + 0.05)


def test_coverage_warning_contrast_with_row_highlight(monkeypatch: pytest.MonkeyPatch) -> None:
    """Warning and selection remain distinct when focus and color modes change."""
    monkeypatch.delenv("NO_COLOR", raising=False)
    app = _CoverageApp()
    app.register_theme(DARK_THEME)
    app.register_theme(LIGHT_THEME)
    system = "ansi-dark" if app.get_theme("ansi-dark") else "textual-ansi"

    async def check() -> None:
        async with app.run_test(size=(65, 30)) as pilot:
            pane = app.query_one(CoveragePane)
            listed = pane.query_one(OptionList)
            coverage = Coverage(checks={"S1": "warning: two outcomes"})
            pane.show(coverage, grouped_checks(coverage))
            highlighted = listed.get_option_index("check:S1")
            listed.highlighted = highlighted
            listed.focus()
            await pilot.press("enter")
            assert pane.opened == {"S1"}

            for theme in (LIGHT_THEME.name, DARK_THEME.name, system, LIGHT_THEME.name):
                app.theme = theme
                listed.focus()
                await pilot.pause()
                x, y = listed.content_region.offset
                heading = app.screen.get_style_at(x + 4, y)
                title = app.screen.get_style_at(x + 4, y + 1)
                warning = app.screen.get_style_at(x + 4, y + 2)
                assert heading.bold and not heading.dim
                assert warning.bgcolor == title.bgcolor != heading.bgcolor
                assert warning.color != title.color
                assert _contrast(title) >= 4.5
                assert _contrast(warning) >= 4.5
                assert listed.highlighted == highlighted
                assert pane.opened == {"S1"}

                app.screen.set_focus(None)
                await pilot.pause()
                blurred = app.screen.get_style_at(x + 4, y + 2)
                assert blurred.bgcolor is not None and warning.bgcolor is not None
                assert _luminance(warning.bgcolor) > _luminance(blurred.bgcolor)
                if theme != system:
                    assert heading.bgcolor is not None
                    assert _contrast(heading) >= 4.5
                    assert _luminance(blurred.bgcolor) > _luminance(heading.bgcolor)
                assert blurred.color == warning.color
                assert _contrast(blurred) >= 4.5

    asyncio.run(check())
