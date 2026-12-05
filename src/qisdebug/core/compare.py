"""Comparison arithmetic: states, distributions and gate sequences.

Ported from 0.2's ``_analysis.py`` with one fix: two states that differ only
by a global phase now compare as matching (fidelity is what decides, not the
raw amplitudes).
"""

from __future__ import annotations

import difflib
from collections.abc import Mapping, Sequence

import numpy as np
from numpy.typing import ArrayLike
from pydantic import BaseModel, Field

from .model import Op


class StateComparison(BaseModel):
    """How close an actual state is to an expected one."""

    fidelity: float
    matched: bool
    largest_differences: list[tuple[str, float, float]] = Field(default_factory=list)


class DistributionComparison(BaseModel):
    """How far an actual distribution is from an expected one."""

    total_variation: float
    matched: bool
    largest_differences: list[tuple[str, float, float]] = Field(default_factory=list)


class GateChange(BaseModel):
    """One aligned difference between two gate sequences."""

    kind: str
    a_start: int
    a_end: int
    b_start: int
    b_end: int


def compare_states(
    expected: ArrayLike, actual: ArrayLike, *, atol: float = 1e-6, top: int = 5
) -> StateComparison:
    """Compare two statevectors by fidelity, ignoring global phase."""
    e = np.asarray(expected, dtype=complex)
    a = np.asarray(actual, dtype=complex)
    fidelity = float(abs(np.vdot(e, a)) ** 2)
    width = max(1, int(round(np.log2(max(len(e), 1)))))
    probabilities = [
        (format(i, f"0{width}b"), float(abs(x) ** 2), float(abs(y) ** 2))
        for i, (x, y) in enumerate(zip(e, a))
    ]
    probabilities.sort(key=lambda item: abs(item[1] - item[2]), reverse=True)
    return StateComparison(
        fidelity=fidelity,
        matched=fidelity >= 1 - atol,
        largest_differences=[item for item in probabilities[:top] if abs(item[1] - item[2]) > atol],
    )


def compare_distributions(
    expected: Mapping[str, float], actual: Mapping[str, float], *, atol: float = 0.02, top: int = 5
) -> DistributionComparison:
    """Compare two probability distributions by total variation distance."""
    keys = sorted(set(expected) | set(actual))
    differences = [
        (key, float(expected.get(key, 0.0)), float(actual.get(key, 0.0))) for key in keys
    ]
    tvd = 0.5 * sum(abs(e - a) for _, e, a in differences)
    differences.sort(key=lambda item: abs(item[1] - item[2]), reverse=True)
    return DistributionComparison(
        total_variation=tvd,
        matched=tvd <= atol,
        largest_differences=[item for item in differences[:top] if abs(item[1] - item[2]) > 0],
    )


def normalize_counts(counts: Mapping[str, int]) -> dict[str, float]:
    """Turn counts into frequencies."""
    total = sum(counts.values())
    return {key: value / total for key, value in counts.items()} if total else {}


def align_ops(
    a: Sequence[Op], b: Sequence[Op], *, include_parameters: bool = False,
) -> list[GateChange]:
    """Return the insert/delete/replace blocks that turn gate sequence ``a`` into ``b``."""
    keys_a = [_gate_key(op, include_parameters) for op in a]
    keys_b = [_gate_key(op, include_parameters) for op in b]
    matcher = difflib.SequenceMatcher(a=keys_a, b=keys_b, autojunk=False)
    return [
        GateChange(kind=tag, a_start=i1, a_end=i2, b_start=j1, b_end=j2)
        for tag, i1, i2, j1, j2 in matcher.get_opcodes()
        if tag != "equal"
    ]


def _gate_key(op: Op, include_parameters: bool) -> tuple[object, ...]:
    parameters = tuple(op.params) if include_parameters else ()
    return op.name, tuple(op.qubits), tuple(op.clbits), parameters
