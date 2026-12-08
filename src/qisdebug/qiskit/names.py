"""S14: a gate of the user's own named like a standard gate, which backends run instead.

Simulators, Aer and the transpiler know Qiskit's standard gates by name: a
subcircuit named ``"h"`` turned into a gate runs as a Hadamard, whatever its
definition does, while ``Statevector`` and the Statevector primitives follow
the definition. Nothing warns (Qiskit #16938: names that collide with
built-in ones are not supported). Every circuit that ran is checked as
built, so a run on hardware or a noisy simulator is covered too.
"""

from __future__ import annotations

from ..core.adapter import Skip
from ..core.checks import CheckContext, CheckResult, Detail, make_finding
from ..core.model import Finding, FindingTarget, SourceLoc
from . import shadow
from .state_checks import circuits_ran, op_at


def _message(gate: shadow.ShadowedGate) -> str:
    where = (
        ""
        if not gate.path
        else " inside the definition of " + " → ".join(f"`{name}`" for name in gate.path)
    )
    return (
        f"a gate of your own is named `{gate.name}`{where}, like Qiskit's {gate.standard}, but "
        "does something else. Simulators and the transpiler know gates by name and put "
        f"the standard {gate.standard} in its place (`Statevector` and the Statevector "
        "primitives follow your definition), so the result depends on where it runs"
    )


def _finding(
    program: str, at: SourceLoc | None, position: int, gate: shadow.ShadowedGate
) -> Finding:
    detail = Detail(
        next_step=(
            'Give it a name no standard gate has: `QuantumCircuit(1, name="flip")` before '
            '`to_gate()`, or `gate.name = "flip"`. A `label` changes only the drawing.'
        ),
        target=FindingTarget(program=program, op_start=position, op_end=position),
        evidence={"name": gate.name, "standard": gate.standard, "inside": list(gate.path)},
    )
    return make_finding("S14", "problem", _message(gate), at, detail)


def standard_name_taken(context: CheckContext) -> CheckResult:
    """S14: a gate of the user's own named like a standard gate that does something else."""
    result = CheckResult()
    reported: set[tuple[str, str, int]] = set()
    for execution, item, data, _ in circuits_ran(context):
        found = shadow.shadowed_gates(data)
        if isinstance(found, Skip):
            result.skipped.append(found.reason)
            continue
        result.saw(execution.at)
        for position, gate in sorted(found.items()):
            program, op = op_at(context, item, position)
            at = op.at if op is not None else execution.at
            key = (gate.name, at.file if at else "", at.line if at else 0)
            if key in reported:
                continue
            reported.add(key)
            result.findings.append(_finding(program, at, position, gate))
    return result


CHECKS = [("S14", standard_name_taken)]
