"""Matplotlib images for the state pane, drawn in the window's light or dark theme.

Figures are built with :class:`matplotlib.figure.Figure`, not pyplot, so
they can be drawn on pywebview's worker threads. The probability bars and
amplitude table are drawn by the page itself; this module draws what needs
3D: one Bloch sphere per qubit, from the vectors in
:class:`qisdebug.core.query.StateView`. Qiskit's own circuit drawing comes
from :func:`qisdebug.core.drawings.drawing`, since only the adapter may import
Qiskit.
"""

from __future__ import annotations

import importlib.util
import io
from collections.abc import Sequence
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from mpl_toolkits.mplot3d.axes3d import Axes3D

    from ..core.model import Register

MAX_SPHERES = 16
SUBSCRIPTS = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")
LIGHT = {"fg": "#1f2328", "grid": "#c5cad1", "arrow": "#0969da"}
DARK = {"fg": "#e6edf3", "grid": "#3d444d", "arrow": "#4493f8"}


def matplotlib_missing() -> str | None:
    """Return why images cannot be drawn, or None when matplotlib is installed."""
    if importlib.util.find_spec("matplotlib") is None:
        return 'images need matplotlib: pip install "qisdebug[gui]"'
    return None


CIRCLE = np.linspace(0, 2 * np.pi, 120)
HEAD_LENGTH = 0.3
HEAD_RADIUS = 0.11
MIN_ARROW = 0.05


def _ring(unit: np.ndarray) -> np.ndarray:
    """Return 24 unit vectors around ``unit``, at right angles to it, for a cone's base."""
    helper = np.array([1.0, 0.0, 0.0]) if abs(unit[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    side = np.cross(unit, helper)
    side /= np.linalg.norm(side)
    other = np.cross(unit, side)
    around = np.linspace(0, 2 * np.pi, 24)
    return np.cos(around)[:, None] * side + np.sin(around)[:, None] * other


def _cone(axes: Axes3D, tip: np.ndarray, direction: np.ndarray, colour: str) -> None:
    """Draw a solid arrowhead: a cone whose point is at ``tip``, pointing along ``direction``."""
    unit = direction / np.linalg.norm(direction)
    along = np.array([0.0, 1.0])
    base = tip - unit * HEAD_LENGTH
    ring = _ring(unit)
    # One row at the base circle, one at the point; plot_surface fills between them.
    points = base + ring[None, :, :] * HEAD_RADIUS * (1 - along)[:, None, None]
    points = points + unit * HEAD_LENGTH * along[:, None, None]
    axes.plot_surface(
        points[..., 0], points[..., 1], points[..., 2], color=colour, shade=False, linewidth=0
    )


def _frame(axes: Axes3D, colours: dict[str, str]) -> None:
    """Draw the sphere itself: three great circles, the x, y, z axes and the pole labels."""
    axes.set_axis_off()
    axes.set_box_aspect((1, 1, 1))
    cos, sin, zero = np.cos(CIRCLE), np.sin(CIRCLE), 0 * CIRCLE
    for circle in ((cos, sin, zero), (cos, zero, sin), (zero, cos, sin)):
        axes.plot(*circle, color=colours["grid"], linewidth=0.8)
    for axis in np.eye(3):
        axes.plot(*np.stack([-axis, axis], axis=1), color=colours["grid"], linewidth=0.6, alpha=0.7)
    for label, position in (("|0⟩", (0, 0, 1.25)), ("|1⟩", (0, 0, -1.35))):
        axes.text(*position, label, color=colours["fg"], ha="center", fontsize=8)
    axes.text(1.25, 0, 0, "x", color=colours["fg"], fontsize=7, alpha=0.7)
    axes.text(0, 1.25, 0, "y", color=colours["fg"], fontsize=7, alpha=0.7)


def _sphere(
    axes: Axes3D, label: str, vector: tuple[float, float, float], colours: dict[str, str]
) -> None:
    """Draw one qubit's sphere outline, axes, poles and state arrow on 3D ``axes``.

    The arrow is a solid shaft with a cone for its head. A vector of length
    about 0 (a qubit entangled with the others, or mixed) has no direction,
    so it is drawn as a dot at the centre and the title says so.
    """
    _frame(axes, colours)
    tip = np.array(vector, dtype=float)
    length = float(np.linalg.norm(tip))
    if length < MIN_ARROW:
        axes.scatter([0], [0], 0, color=colours["arrow"], s=28, depthshade=False)
        title = f"{label}  |r|={length:.2f}\nentangled or mixed"
    else:
        shaft_end = tip * max(length - HEAD_LENGTH, 0) / length
        shaft = np.stack([np.zeros(3), shaft_end], axis=1)
        axes.plot(*shaft, color=colours["arrow"], linewidth=2.6)
        _cone(axes, tip, tip, colours["arrow"])
        title = f"{label}  |r|={length:.2f}"
    axes.set_title(title, color=colours["fg"], fontsize=9, parse_math=False)
    for limit in (axes.set_xlim, axes.set_ylim, axes.set_zlim):
        limit(-1, 1)


def _qubit_labels(qubits: Sequence[int], registers: Sequence[Register]) -> list[str]:
    labels: dict[int, str] = {}
    for register in registers:
        if register.name:
            for index, bit in enumerate(register.bits):
                if bit in qubits:
                    labels.setdefault(bit, register.name + str(index).translate(SUBSCRIPTS))
    return [labels.get(bit, f"q{bit}") for bit in qubits]


def bloch(
    vectors: list[tuple[float, float, float]], dark: bool, registers: Sequence[Register] = (),
    qubits: Sequence[int] | None = None,
) -> bytes:
    """Return one Bloch sphere per qubit (qubit 0 first) as PNG bytes."""
    from matplotlib.figure import Figure

    shown = vectors[:MAX_SPHERES]
    columns = min(len(shown), 4) or 1
    wires = list(range(len(shown))) if qubits is None else qubits[:len(shown)]
    rows = (len(shown) + columns - 1) // columns or 1
    figure = Figure(figsize=(2.4 * columns, 2.5 * rows))
    for position, (vector, label) in enumerate(zip(shown, _qubit_labels(wires, registers)), 1):
        axes: Axes3D = figure.add_subplot(rows, columns, position, projection="3d")
        _sphere(axes, label, vector, DARK if dark else LIGHT)
    buffer = io.BytesIO()
    figure.savefig(buffer, format="png", dpi=110, bbox_inches="tight", transparent=True)
    return buffer.getvalue()
