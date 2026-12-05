"""Quantum notation used by the terminal diagrams and state views."""

from __future__ import annotations

import math


def pi_multiple(radians: float) -> str | None:
    """Return zero or a small exact multiple of π, when one fits."""
    if radians == 0:
        return "0"
    ratio = radians / math.pi
    for denominator in (1, 2, 3, 4, 6, 8):
        scaled = ratio * denominator
        numerator = round(scaled)
        if numerator and abs(scaled - numerator) < 1e-9:
            term = "π" if numerator == 1 else "-π" if numerator == -1 else f"{numerator}π"
            return term if denominator == 1 else f"{term}/{denominator}"
    return None


def phase_label(radians: float) -> str:
    """Show a phase as zero, a small multiple of π, or a rounded coefficient."""
    exact = pi_multiple(radians)
    if exact is not None:
        return exact
    coefficient = round(radians / math.pi, 3)
    return pi_multiple(coefficient * math.pi) or f"{coefficient:g}π"
