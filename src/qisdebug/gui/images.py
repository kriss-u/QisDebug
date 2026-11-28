"""Matplotlib images for the state pane, drawn in the window's light or dark theme.

Figures are built with :class:`matplotlib.figure.Figure`, not pyplot, so
they can be drawn on pywebview's worker threads. The probability bars and
amplitude table are drawn by the page itself; this module draws what needs
3D: one Bloch sphere per qubit, from the vectors in
:class:`qisdebug.core.query.StateView`. Qiskit's own circuit drawing comes
from :func:`qisdebug.core.query.drawing`, since only the adapter may import
Qiskit.
"""

from __future__ import annotations

import importlib.util
import io
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from mpl_toolkits.mplot3d.axes3d import Axes3D

MAX_SPHERES = 16
LIGHT = {"fg": "#1f2328", "grid": "#c5cad1", "arrow": "#0969da"}
DARK = {"fg": "#e6edf3", "grid": "#3d444d", "arrow": "#4493f8"}


def matplotlib_missing() -> str | None:
    """Return why images cannot be drawn, or None when matplotlib is installed."""
    if importlib.util.find_spec("matplotlib") is None:
        return 'images need matplotlib: pip install "qisdebug[gui]"'
    return None


CIRCLE = np.linspace(0, 2 * np.pi, 120)


def _sphere(
    axes: Axes3D, qubit: int, vector: tuple[float, float, float], colours: dict[str, str]
) -> None:
    """Draw one qubit's sphere outline, poles and state arrow on 3D ``axes``."""
    x, y, z = vector
    axes.set_axis_off()
    axes.set_box_aspect((1, 1, 1))
    cos, sin, zero = np.cos(CIRCLE), np.sin(CIRCLE), 0 * CIRCLE
    for circle in ((cos, sin, zero), (cos, zero, sin), (zero, cos, sin)):
        axes.plot(*circle, color=colours["grid"], linewidth=0.8)
    for label, position in (("|0⟩", (0, 0, 1.25)), ("|1⟩", (0, 0, -1.35))):
        axes.text(*position, label, color=colours["fg"], ha="center", fontsize=8)
    axes.quiver(0, 0, 0, x, y, z, color=colours["arrow"], linewidth=2, arrow_length_ratio=0.15)
    length = float(np.sqrt(x * x + y * y + z * z))
    axes.set_title(f"q{qubit}  |r|={length:.2f}", color=colours["fg"], fontsize=9)
    for limit in (axes.set_xlim, axes.set_ylim, axes.set_zlim):
        limit(-1, 1)


def bloch(vectors: list[tuple[float, float, float]], dark: bool) -> bytes:
    """Return one Bloch sphere per qubit (qubit 0 first) as PNG bytes."""
    from matplotlib.figure import Figure

    shown = vectors[:MAX_SPHERES]
    columns = min(len(shown), 4) or 1
    rows = (len(shown) + columns - 1) // columns or 1
    figure = Figure(figsize=(2.4 * columns, 2.5 * rows))
    for qubit, vector in enumerate(shown):
        axes: Axes3D = figure.add_subplot(rows, columns, qubit + 1, projection="3d")
        _sphere(axes, qubit, vector, DARK if dark else LIGHT)
    buffer = io.BytesIO()
    figure.savefig(buffer, format="png", dpi=110, bbox_inches="tight", transparent=True)
    return buffer.getvalue()
