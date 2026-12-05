"""State and conditional state summaries shared by the query and views."""

from __future__ import annotations

import cmath

import numpy as np
from numpy.typing import NDArray
from pydantic import BaseModel, Field

from .adapter import Amplitudes, PartialMeasurement, Skip
from .measurements import MeasurementView


class Amplitude(BaseModel):
    """One basis state's amplitude, as magnitude and phase (radians)."""

    basis: str
    magnitude: float
    phase: float
    probability: float


class StateSummary(BaseModel):
    """The basis amplitudes and single-qubit reductions of a statevector."""

    num_qubits: int | None = None
    top: list[Amplitude] = Field(default_factory=list)
    p1: list[float] = Field(default_factory=list)
    bloch: list[tuple[float, float, float]] = Field(default_factory=list)


class Branch(StateSummary):
    """One ideal state of the remaining qubits, conditioned on recorded bit values."""

    bits: str
    probability: float


class RemainingState(BaseModel):
    """Conditional states after a partial measurement, on the qubits listed here."""

    qubits: list[int] = Field(default_factory=list)
    branches: list[Branch] = Field(default_factory=list)
    omitted: int = 0
    skipped: str | None = None


class StateView(StateSummary):
    """Amplitudes or measurement outcomes after a prefix, with qubit 0 on the right."""

    program: str
    upto_op: int
    measurements: list[MeasurementView] = Field(default_factory=list)
    remaining: RemainingState | None = None
    skipped: str | None = None
    bit_order: str = "qubit 0 is the rightmost character of each basis label"


def summarize_state(view: StateView, vector: Amplitudes, top_k: int) -> StateView:
    """Fill the view with the statevector's top amplitudes, P(1) and Bloch vectors."""
    return view.model_copy(update=dict(_summary(vector, top_k)))


def conditional_view(
    state: PartialMeasurement | Skip | None, top_k: int
) -> RemainingState | None:
    """Summarize each available conditional state, preserving the circuit's wire indices."""
    if state is None:
        return None
    if isinstance(state, Skip):
        return RemainingState(skipped=state.reason)
    return RemainingState(
        qubits=state.qubits,
        branches=[
            Branch(bits=branch.bits, probability=branch.probability,
                   **dict(_summary(branch.amplitudes, top_k)))
            for branch in state.branches
        ],
        omitted=state.omitted,
    )


def remaining_text(remaining: RemainingState | None) -> str:
    """Format the ideal conditional states for copying."""
    if remaining is None:
        return ""
    if remaining.skipped:
        return f"\n\nConditional state unavailable: {remaining.skipped}"
    lines = ["", "", "Ideal state of remaining qubits",
             "Qubits (rightmost first): " + ", ".join(f"q{q}" for q in remaining.qubits)]
    for branch in remaining.branches:
        lines.append(f"Outcome {branch.bits} ({branch.probability:.2%})")
        lines.extend(
            f"|{a.basis}⟩  p={a.probability:.4f}  |a|={a.magnitude:.4f}  phase={a.phase:+.4f} rad"
            for a in branch.top
        )
        for qubit, (x, y, z) in zip(remaining.qubits, branch.bloch):
            lines.append(f"q{qubit}  Bloch ({x:.3f}, {y:.3f}, {z:.3f})")
    if remaining.omitted:
        lines.append(f"{remaining.omitted:,} more ideal branches")
    return "\n".join(lines)


def _summary(vector: Amplitudes, top_k: int) -> StateSummary:
    """Return ``view`` filled from a full state: its top amplitudes, P(1) and Bloch vectors."""
    width = int(round(np.log2(len(vector))))
    probabilities = vector.real**2 + vector.imag**2
    order = _largest(probabilities, top_k)
    top = [
        Amplitude(
            basis=format(int(i), f"0{max(width, 1)}b"),
            magnitude=float(abs(vector[i])),
            phase=float(cmath.phase(complex(vector[i]))),
            probability=float(probabilities[i]),
        )
        for i in order
        if probabilities[i] > 1e-12
    ]
    p1 = _ones(probabilities, width)
    bloch = _bloch(vector, p1, float(probabilities.sum()))
    return StateSummary(num_qubits=width, top=top, p1=p1, bloch=bloch)


def _largest(probabilities: NDArray[np.float64], count: int) -> NDArray[np.intp]:
    """Return the indices of the ``count`` largest probabilities, largest first, ties by index.

    Probabilities equal to 12 places count as tied (a uniform state's differ
    only by rounding), so the lowest basis states win ties. A partial sort:
    a full one of a 24-qubit state takes seconds.
    """
    rounded = np.round(probabilities, 12)
    if count >= len(rounded):
        return np.argsort(-rounded, kind="stable")
    cut = rounded[np.argpartition(-rounded, count - 1)[count - 1]]
    above = np.flatnonzero(rounded > cut)
    tied = np.flatnonzero(rounded == cut)[: count - len(above)]
    chosen = np.concatenate([above, tied])
    return chosen[np.lexsort((chosen, -rounded[chosen]))]


def _ones(probabilities: NDArray[np.float64], width: int) -> list[float]:
    """Return each qubit's probability of reading 1.

    The probabilities are viewed as a matrix (high qubits by low qubits);
    its column sums hold the low qubits' marginals and its row sums the
    high ones', so two passes over the state cover every qubit.
    """
    half = width // 2
    grid = probabilities.reshape(2 ** (width - half), 2**half)
    low, high = grid.sum(axis=0), grid.sum(axis=1)
    ones = []
    for qubit in range(width):
        part, shift = (low, qubit) if qubit < half else (high, qubit - half)
        ones.append(float(part.reshape(-1, 2, 2**shift)[:, 1, :].sum()))
    return ones


def _bloch(
    vector: Amplitudes, ones: list[float], total: float
) -> list[tuple[float, float, float]]:
    """Return each qubit's Bloch vector, from its reduced density matrix.

    ``z`` is P(0) - P(1), which is ``total - 2 * P(1)`` with ``total`` the
    state's squared norm; the coherence takes one pass per qubit.
    """
    conjugate = vector.conj()
    vectors = []
    for qubit, one in enumerate(ones):
        left = conjugate.reshape(-1, 2, 2**qubit)[:, 0, :]
        right = vector.reshape(-1, 2, 2**qubit)[:, 1, :]
        coherence = complex(np.einsum("ij,ij->", left, right))
        vectors.append((2 * coherence.real, 2 * coherence.imag, total - 2 * one))
    return vectors
