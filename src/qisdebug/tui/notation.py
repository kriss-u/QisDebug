"""Quantum notation used by the terminal diagrams and state views."""

from __future__ import annotations

import math
from collections.abc import Sequence

from ..core.model import Register

SUBSCRIPTS = str.maketrans("0123456789", "₀₁₂₃₄₅₆₇₈₉")


def register_positions(
    count: int, registers: Sequence[Register]
) -> dict[int, tuple[Register, int]]:
    """Map each flat bit index to its first named register and local index."""
    positions: dict[int, tuple[Register, int]] = {}
    for register in registers:
        if register.name:
            for index, bit in enumerate(register.bits):
                if 0 <= bit < count:
                    positions.setdefault(bit, (register, index))
    return positions


def indexed_name(name: str, index: int) -> str:
    """Write a register name with its index in subscript."""
    return name + str(index).translate(SUBSCRIPTS)


def qubit_labels(count: int, registers: Sequence[Register] = ()) -> list[str]:
    """Return labels for the qubits in circuit order."""
    names = {
        bit: indexed_name(register.name, index)
        for bit, (register, index) in register_positions(count, registers).items()
    }
    return [names.get(index, f"q{index}") for index in range(count)]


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
