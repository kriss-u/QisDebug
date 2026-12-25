"""C4, C5, S15 and S17: what the user's code did with quantum objects outside a circuit.

* **C4** a ``==`` between two ``Operator``, ``Statevector`` or
  ``SparsePauliOp`` objects found them different, though they are the same
  up to a global phase or a reordering of terms (warning). ``==`` compares
  exactly, so code that branches on it, or asserts it, reads two equal
  states as different.
* **S15** a standard gate renamed after it was built (``gate.name = ...``,
  warning). A copy, a transpile or QPY gives it back its standard name, so
  a noise model, a target or ``count_ops`` that looks for the new name
  misses it (Qiskit #14387).
* **C5** ``marginal_counts`` given its indices in an order it does not keep
  (warning): the keys it returns hold the bits in circuit order.
* **S17** a circuit written as QPY or OpenQASM 3 that the format stores as a
  different one (problem): an inverted ``StatePreparation`` in QPY (Qiskit
  #17000), a gate's parameters exchanged in OpenQASM 3 (Qiskit #17572).
"""

from __future__ import annotations

import math

from ..model import ComparisonNote, ExportNote, MarginalNote, RenameNote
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


FORMATS = {"qpy": "QPY", "qasm3": "OpenQASM 3"}
EXPORT_STEP = (
    "Write the gate's contents instead: `circuit.decompose(gate_name)` before saving, and "
    "compare the loaded circuit with the one saved."
)


def _export_message(note: ExportNote) -> str:
    if note.format == "qpy":
        changed = ", ".join(f"`{c.given}` loads back as `{c.written}`" for c in note.changes)
        return f"QPY does not store this circuit as it is, and does not say so: {changed}"
    changed = "; ".join(f"`{c.written}` is called as `{c.given}`" for c in note.changes)
    return (
        "the OpenQASM 3 written here gives a gate its parameters in one order and defines it "
        f"in another, so its values are exchanged: {changed}"
    )


def changed_by_export(context: CheckContext) -> CheckResult:
    """S17: a circuit written to a file format that stores another circuit in its place."""
    result = CheckResult()
    reported: set[tuple[str, int]] = set()
    for note in context.run.exports:
        result.saw(note.at)
        if not note.changes or (note.at.file, note.at.line) in reported:
            continue
        reported.add((note.at.file, note.at.line))
        detail = Detail(
            next_step=EXPORT_STEP,
            evidence={"format": FORMATS[note.format], "gates": [c.gate for c in note.changes]},
        )
        result.findings.append(
            make_finding("S17", "problem", _export_message(note), note.at, detail)
        )
    return result


def _marginal_message(note: MarginalNote) -> str:
    return (
        f"`marginal_counts` was given the indices {note.indices}, but it ignores their order: "
        f"the counts it returns are those of {sorted(note.indices)}, with bit "
        f"{min(note.indices)} rightmost"
    )


def marginal_order(context: CheckContext) -> CheckResult:
    """C5: ``marginal_counts`` given its indices in an order it does not keep."""
    result = CheckResult()
    reported: set[tuple[str, int]] = set()
    for note in context.run.marginals:
        result.saw(note.at)
        where = (note.at.file, note.at.line)
        if note.indices == sorted(note.indices) or note.same_either_way or where in reported:
            continue
        reported.add(where)
        detail = Detail(
            next_step="Use `marginal_distribution(counts, indices)`, which keeps the order, or "
            "list the indices in increasing order and read the key that way.",
            evidence={"indices": [str(index) for index in note.indices]},
        )
        result.findings.append(
            make_finding("C5", "warning", _marginal_message(note), note.at, detail)
        )
    return result


CHECKS = [
    ("C4", exact_comparison),
    ("C5", marginal_order),
    ("S15", renamed_standard_gate),
    ("S17", changed_by_export),
]
