"""S13: a Pauli operator whose phase is not the one the user's code gave it.

The adapter records a Pauli the user's code built from ``(z, x, phase)``
with a phase that is not one integer, and one whose qubits it selected
(``pauli[0:2]``) from a Pauli with a phase. An array of phases keeps only
its first value and a phase with a fraction is read two ways, so both are
problems. Selecting qubits always drops the phase, which code may want, so
that is a warning.
"""

from __future__ import annotations

from typing import NamedTuple

from ..model import PauliNote, Severity
from .base import CheckContext, CheckResult, Detail, make_finding

PREFIXES = ("-i", "-", "i")
ARRAY_STEP = "Pass the one phase meant, as an integer from 0 to 3 (the power of -i)."
FRACTION_STEP = "Round the phase before passing it: `round(phase) % 4`."
SELECTION_STEP = (
    "Remove the other qubits with `pauli.delete([...])`, which keeps the phase, or set "
    "`selected.phase = pauli.phase`."
)


class _Report(NamedTuple):
    """What S13 says about one Pauli."""

    severity: Severity
    message: str
    step: str


def _prefix(label: str) -> str:
    """Return the phase a Pauli label starts with (``-i``, ``-``, ``i``), or ``""``."""
    return next((prefix for prefix in PREFIXES if label.startswith(prefix)), "")


def _spelled(values: list[float]) -> str:
    return ", ".join(f"{value:g}" if value.is_integer() else repr(value) for value in values)


def _array_finding(note: PauliNote) -> str:
    shown = _spelled(note.given) + (", ..." if note.size > len(note.given) else "")
    return (
        f"`Pauli((z, x, phase))` was given {note.size} phases, [{shown}], where one "
        f"integer belongs: Qiskit keeps them all but reads only the first, so this Pauli "
        f"is `{note.label}` in its label, its products and its matrix, and the Estimator "
        "raises on it"
    )


def _fraction_finding(note: PauliNote) -> str:
    return (
        f"`Pauli((z, x, phase))` was given the phase {note.given[0]!r}, which is not a whole "
        f"number: its label and its products with other Paulis drop the fraction "
        f"(`{note.label}`), while its matrix and expectation values use "
        f"{note.given[0]!r}, and the Estimator raises on it"
    )


def _report(note: PauliNote) -> _Report | None:
    """Return what to report about ``note``, or None when its phase is the one given."""
    if note.kind == "selection":
        return _Report("warning", _selection_message(note), SELECTION_STEP)
    if note.size > 1:
        return _Report("problem", _array_finding(note), ARRAY_STEP)
    if note.given and not note.given[0].is_integer():
        return _Report("problem", _fraction_finding(note), FRACTION_STEP)
    return None


def _selection_message(note: PauliNote) -> str:
    source = note.source or ""
    return (
        f"selecting qubits of `{source}` returns `{note.label}`: Qiskit drops the phase "
        f"(`{_prefix(source)}`) when it selects qubits, so anything computed from this "
        "Pauli misses that factor"
    )


def pauli_phase_lost(context: CheckContext) -> CheckResult:
    """S13: a Pauli whose phase was given as an array or a fraction, or dropped by selection."""
    result = CheckResult()
    reported: set[tuple[str, int, str]] = set()
    for note in context.run.paulis:
        result.saw(note.at)
        where = (note.at.file, note.at.line, note.kind)
        report = _report(note)
        if report is None or where in reported:
            continue
        reported.add(where)
        detail = Detail(
            next_step=report.step,
            evidence={"label": note.label, "source": note.source, "given": note.size},
        )
        result.findings.append(
            make_finding("S13", report.severity, report.message, note.at, detail)
        )
    return result


CHECKS = [("S13", pauli_phase_lost)]
