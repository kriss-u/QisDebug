"""C4 and S15: what the user's code did to quantum objects outside a circuit.

* **C4** a ``==`` between two ``Operator``, ``Statevector`` or
  ``SparsePauliOp`` objects found them different, though they are the same
  up to a global phase or a reordering of terms (warning). ``==`` compares
  exactly, so code that branches on it, or asserts it, reads two equal
  states as different.
* **S15** a standard gate renamed after it was built (``gate.name = ...``,
  warning). A copy, a transpile or QPY gives it back its standard name, so
  a noise model, a target or ``count_ops`` that looks for the new name
  misses it (Qiskit #14387).
"""

from __future__ import annotations

import math

from ..model import ComparisonNote, RenameNote
from .base import CheckContext, CheckResult, Detail, make_finding

EQUIV_STEP = (
    "Compare with `a.equiv(b)`, which ignores the global phase (and, for a SparsePauliOp, the "
    "order of its terms)."
)
RENAME_STEP = (
    "Make a gate of your own under that name instead: `Gate(name, num_qubits, params)` with a "
    "definition, or `to_gate()` on `QuantumCircuit(n, name=...)`. A noise model can name the "
    "standard gate itself."
)


def _phase(phase: float | None) -> str:
    if phase is None:
        return ""
    return f" (e^(iφ) with φ = {phase / math.pi:.3g}π)"


def _comparison_message(note: ComparisonNote) -> str:
    if note.reason == "terms":
        return (
            "`==` compared two SparsePauliOps term by term and found them different, but they "
            "are the same operator: their terms are in another order or not simplified"
        )
    return (
        f"`==` compared two {note.kind}s exactly and found them different, but they are equal "
        f"up to a global phase{_phase(note.phase)}, which no measurement can see"
    )


def exact_comparison(context: CheckContext) -> CheckResult:
    """C4: ``==`` found two equivalent quantum objects different."""
    result = CheckResult()
    reported: set[tuple[str, int, str]] = set()
    for note in context.run.comparisons:
        result.saw(note.at)
        where = (note.at.file, note.at.line, note.kind)
        if where in reported:
            continue
        reported.add(where)
        detail = Detail(
            next_step=EQUIV_STEP,
            evidence={"kind": note.kind, "reason": note.reason, "phase": note.phase},
        )
        finding = make_finding("C4", "warning", _comparison_message(note), note.at, detail)
        result.findings.append(finding)
    return result


def _rename_message(note: RenameNote) -> str:
    return (
        f"this renames a standard `{note.standard}` gate to `{note.name}` after it was built. "
        f"Qiskit keeps standard gates by their type, so a copy, a transpile or QPY gives it back "
        f"the name `{note.standard}` (a gate with parameters loses it as soon as it is "
        f"appended), and anything that looks for `{note.name}` (a noise model, a target, "
        "`count_ops`) misses it"
    )


def renamed_standard_gate(context: CheckContext) -> CheckResult:
    """S15: a standard gate renamed after it was built."""
    result = CheckResult()
    reported: set[tuple[str, int]] = set()
    for note in context.run.renames:
        result.saw(note.at)
        if (note.at.file, note.at.line) in reported:
            continue
        reported.add((note.at.file, note.at.line))
        detail = Detail(
            next_step=RENAME_STEP, evidence={"standard": note.standard, "name": note.name}
        )
        result.findings.append(
            make_finding("S15", "warning", _rename_message(note), note.at, detail)
        )
    return result


CHECKS = [("C4", exact_comparison), ("S15", renamed_standard_gate)]
