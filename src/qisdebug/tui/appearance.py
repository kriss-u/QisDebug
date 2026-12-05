"""Terminal palettes and the color mode picker."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from typing import ClassVar

from textual import on
from textual.app import App, ComposeResult
from textual.binding import Binding, BindingType
from textual.containers import Vertical
from textual.screen import ModalScreen
from textual.theme import BUILTIN_THEMES
from textual.widgets import Label, OptionList

from .._appearance import ColorMode, color_mode_path, load_color_mode, save_color_mode


DARK_THEME = replace(
    BUILTIN_THEMES["textual-dark"],
    name="qisdebug-dark",
    background="#142039",
    surface="#172840",
    panel="#203550",
    luminosity_spread=0.12,
)
LIGHT_THEME = replace(
    BUILTIN_THEMES["textual-light"],
    name="qisdebug-light",
    foreground="#192739",
    background="#f7fbff",
    surface="#e4eef7",
    panel="#d9e9f8",
)


def _theme(app: App[None], mode: ColorMode) -> str:
    if mode is ColorMode.SYSTEM:
        # Textual 1 used a different name for its native terminal palette.
        return "ansi-dark" if app.get_theme("ansi-dark") else "textual-ansi"
    return DARK_THEME.name if mode is ColorMode.DARK else LIGHT_THEME.name


def restore_color_mode(app: App[None], run_path: Path) -> None:
    """Apply the recorded project's color mode."""
    app.register_theme(DARK_THEME)
    app.register_theme(LIGHT_THEME)
    app.theme = _theme(app, load_color_mode(color_mode_path(run_path)))


class ColorModeScreen(ModalScreen[None]):
    """Pick System, Light, or Dark, or close with Escape."""

    AUTO_FOCUS = "OptionList"
    BINDINGS: ClassVar[list[BindingType]] = [Binding("escape", "cancel", "Cancel")]
    DEFAULT_CSS = """
    ColorModeScreen { align: center middle; background: $background 65%; }
    ColorModeScreen Vertical {
        width: 34; height: auto; padding: 1 2;
        background: $panel; border: solid $primary;
    }
    ColorModeScreen Label { padding: 0 1; text-style: bold; }
    ColorModeScreen OptionList { height: auto; }
    """
    MODES = tuple(ColorMode)

    def __init__(self, run_path: Path) -> None:
        super().__init__()
        self.preference_path = color_mode_path(run_path)

    def compose(self) -> ComposeResult:
        """Show the available choices with the active mode highlighted."""
        with Vertical():
            yield Label("Color mode")
            options = OptionList(*(mode.value.capitalize() for mode in self.MODES))
            themes = [_theme(self.app, mode) for mode in self.MODES]
            options.highlighted = next(
                (i for i, theme in enumerate(themes) if self.app.theme == theme), 0
            )
            yield options

    def action_cancel(self) -> None:
        """Close the picker."""
        self.dismiss()

    @on(OptionList.OptionSelected)
    def _choose(self, event: OptionList.OptionSelected) -> None:
        mode = self.MODES[event.option_index]
        self.app.theme = _theme(self.app, mode)
        try:
            save_color_mode(self.preference_path, mode)
        except OSError:
            self.app.notify("Could not save the color mode.", severity="warning")
        self.dismiss()
