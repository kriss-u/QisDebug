"""S14: a gate of the user's own named like an operation backends run instead.

Simulators, Aer and the transpiler know Qiskit's standard gates by name: a
subcircuit named ``"h"`` turned into a gate runs as a Hadamard, whatever its
definition does, while ``Statevector`` and the Statevector primitives follow
the definition. Nothing warns (Qiskit #16938: names that collide with
built-in ones are not supported). A backend knows its own instructions by
name too: Aer runs a gate named ``"mcx"`` as a multi-controlled X. Every
circuit that ran is checked as built, so a run on hardware or a noisy
simulator is covered too.

A gate whose matrix differs from the operation's is a problem. A gate named
like a backend instruction with no matrix to compare is a problem for the
names Aer was found to run silently in place of the gate (``kraus``,
``qerror_loc``), and a warning otherwise: the backend may run its own.
"""

from __future__ import annotations

from ..core.adapter import Skip
from ..core.checks import CheckContext, CheckResult, Detail, make_finding
from ..core.model import Finding, FindingTarget, SourceLoc
from ..core.model import Execution, ExecItem, Severity
from . import gate_names, shadow
from .state_checks import circuits_ran, op_at

# Checked with Aer 0.18.4: a gate of the user's under these names runs as
# Aer's instruction, without an error, whatever its definition holds.
RUN_BY_NAME = frozenset({"kraus", "qerror_loc"})


def _message(gate: gate_names.ShadowedGate, backend: str) -> str:
    where = (
        ""
        if not gate.path
        else " inside the definition of " + " → ".join(f"`{name}`" for name in gate.path)
    )
    if gate.standard == gate.name:
        runs = "runs" if gate.compared or gate.name in RUN_BY_NAME else "may run"
        return (
            f"a gate of your own is named `{gate.name}`{where}, an instruction {backend} knows "
            f"by name: it {runs} its own `{gate.name}` in place of your definition, which "
            "`Statevector` and the Statevector primitives follow, so the result depends on "
            "where it runs"
        )
    return (
        f"a gate of your own is named `{gate.name}`{where}, like Qiskit's {gate.standard}, but "
        "does something else. Simulators and the transpiler know gates by name and put "
        f"the standard {gate.standard} in its place (`Statevector` and the Statevector "
        "primitives follow your definition), so the result depends on where it runs"
    )


def _severity(gate: gate_names.ShadowedGate) -> Severity:
    return "problem" if gate.compared or gate.name in RUN_BY_NAME else "warning"


def _known(context: CheckContext, execution: Execution, item: ExecItem) -> frozenset[str]:
    """Return the operation names the backend and any transpile target behind ``item`` know."""
    names = set(execution.backend.target.basis) if execution.backend.target else set()
    transpile = context.index.transpile_of(item.program)
    if transpile is not None and transpile.target is not None:
        names.update(transpile.target.basis)
    return frozenset(names)


def _finding(
    program: str,
    at: SourceLoc | None,
    position: int,
    gate: gate_names.ShadowedGate,
    backend: str,
) -> Finding:
    detail = Detail(
        next_step=(
            'Give it a name no standard gate has: `QuantumCircuit(1, name="flip")` before '
            '`to_gate()`, or `gate.name = "flip"`. A `label` changes only the drawing.'
        ),
        target=FindingTarget(program=program, op_start=position, op_end=position),
        evidence={"name": gate.name, "standard": gate.standard, "inside": list(gate.path)},
    )
    return make_finding("S14", _severity(gate), _message(gate, backend), at, detail)


def standard_name_taken(context: CheckContext) -> CheckResult:
    """S14: a gate of the user's own named like a standard gate that does something else."""
    result = CheckResult()
    reported: set[tuple[str, str, int]] = set()
    for execution, item, data, _ in circuits_ran(context):
        found = shadow.shadowed_gates(data, _known(context, execution, item))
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
            backend = f"the backend ({execution.backend.name or execution.backend.cls})"
            result.findings.append(_finding(program, at, position, gate, backend))
    return result


CHECKS = [("S14", standard_name_taken)]
