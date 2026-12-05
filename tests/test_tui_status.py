"""The terminal status bar's colors and shortcut actions."""

import asyncio

import pytest
from textual.app import App, ComposeResult
from textual.widgets import Static

from qisdebug.tui.help import QuickActions


class _StatusApp(App[None]):
    """A pane and the shared status bar, with room for wrapped shortcuts."""

    CSS = "#pane { height: 1fr; background: $background; }"

    def compose(self) -> ComposeResult:
        yield Static("Pane", id="pane")
        yield QuickActions()


def test_status_bar_colors_change_with_the_theme(monkeypatch: pytest.MonkeyPatch) -> None:
    """The bar and its keys stay distinct when changing modes without resizing."""
    monkeypatch.delenv("NO_COLOR", raising=False)
    app = _StatusApp()
    system = "ansi-dark" if app.get_theme("ansi-dark") else "textual-ansi"

    async def check() -> None:
        async with app.run_test(size=(84, 30)) as pilot:
            footer = app.query_one(QuickActions)
            await pilot.pause()
            for theme in ("textual-light", "textual-dark", system, "textual-light"):
                app.theme = theme
                # Inspect the repaint before callbacks queued for after the refresh run.
                app.refresh_css(animate=False)
                x, y = footer.region.offset
                key = app.screen.get_style_at(x + 1, y)
                label = app.screen.get_style_at(x + 7, y)
                pane = app.screen.get_style_at(x, y - 1)
                assert key.bgcolor == label.bgcolor and label.bgcolor != pane.bgcolor
                assert key.color != label.color and key.bold
                assert key.color == footer.get_component_rich_style(
                    "quick-actions--key", partial=True
                ).color
                assert key.meta["@click"] == label.meta["@click"] == "app.tab_key(1)"
                await pilot.pause()

    asyncio.run(check())
