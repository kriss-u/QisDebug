"""The color preference shared by the interactive viewers."""

from __future__ import annotations

from enum import Enum
from pathlib import Path
from tempfile import TemporaryDirectory

from .core.runfile import RUN_DIR_HOME


class ColorMode(str, Enum):
    """The user's choice, before the viewer resolves System."""

    SYSTEM = "system"
    LIGHT = "light"
    DARK = "dark"


def color_mode_path(run_path: Path) -> Path:
    """Find the preference alongside the run's project recordings."""
    home = next(
        (parent for parent in run_path.resolve().parents if parent.name == RUN_DIR_HOME),
        Path.cwd() / RUN_DIR_HOME,
    )
    return home / "color-mode"


def load_color_mode(path: Path) -> ColorMode:
    """Default to System when the preference is missing, unreadable or invalid."""
    try:
        return ColorMode(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return ColorMode.SYSTEM


def save_color_mode(path: Path, mode: ColorMode) -> None:
    """Replace the preference atomically so other viewers can read it safely."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=path.parent) as directory:
        temporary = Path(directory) / path.name
        temporary.write_text(mode.value + "\n", encoding="utf-8")
        temporary.replace(path)
