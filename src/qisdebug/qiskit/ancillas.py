"""S10: an ancilla left entangled when a gate makes the qubits it is entangled with interfere.

A qubit in an ``AncillaRegister`` is scratch space: by Qiskit's convention
it starts in ``|0⟩`` and is returned there. One that still holds a value
computed from other qubits (a Grover oracle's comparison, an adder's carry)
is entangled with them. When a gate that mixes amplitudes (``h``, a QFT, a
rotation) then acts on those qubits, the branches it should make interfere
differ in the ancilla and cannot, so the result is wrong: the ancilla had
to be uncomputed first.

The register type is what makes this certain. Shor's work register and
Simon's second register stay entangled on purpose before a QFT or ``h``,
and nothing in the circuit tells them apart from a forgotten uncompute;
declaring a qubit an ancilla does. An ancilla the circuit measures is read
on purpose and is not examined, and nothing after the first measurement
or reset is walked. A leftover ancilla followed only by measurements
changes no counts and is not reported.
"""

from __future__ import annotations

from ..core.adapter import Skip
from ..core.checks import CheckContext, CheckResult, Detail, make_finding
from ..core.model import Execution, ExecItem, Finding, FindingTarget, Program, SourceLoc
from . import shadow
from .shadow import AncillaLeak
from .state_checks import circuits_ran, op_at


def _line(loc: SourceLoc | None, home: SourceLoc | None) -> str:
    """Return ``line 12``, or ``file.py:12`` for a line in another file than ``home``."""
    if loc is None:
        return "a later gate"
    if home is not None and loc.file == home.file:
        return f"line {loc.line}"
    return f"{loc.file}:{loc.line}"


def _finding(
    context: CheckContext, execution: Execution, item: ExecItem, leak: AncillaLeak, gate: str
) -> Finding:
    """Return the S10 finding for ``leak``, placed at the ancilla's last gate.

    That is where the missing uncompute belongs; the mixing ``gate`` that
    needed it is the related place.
    """
    program, last = op_at(context, item, leak.entangled_by)
    _, mixing = op_at(context, item, leak.position)
    needed = mixing.at if mixing else None
    at = last.at if last and last.at else needed or execution.at
    message = (
        f"ancilla `{leak.label}` (qubit {leak.ancilla}) is left entangled with qubit "
        f"{leak.partner} after its last gate here, and never returned to |0⟩; the "
        f"`{gate}` at {_line(needed, at)} then acts on qubit {leak.partner}, and the "
        f"branches it should make interfere differ in the ancilla, so they cannot"
    )
    detail = Detail(
        next_step=f"Uncompute the ancilla after this gate, before {_line(needed, at)}: "
        "apply the gates that computed it again in reverse order. If the qubit is meant "
        "to hold part of the answer, put it in a QuantumRegister instead of an "
        "AncillaRegister.",
        target=FindingTarget(
            program=program, op_start=leak.entangled_by, op_end=leak.entangled_by
        ),
        related=[needed] if needed else [],
        evidence={"ancilla": leak.ancilla, "partner": leak.partner},
    )
    return make_finding("S10", "problem", message, at, detail)


def _declared(program: Program | None) -> dict[int, str]:
    """Return the qubits ``program`` holds in ancilla registers, labelled like ``anc[0]``."""
    if program is None:
        return {}
    return {
        qubit: f"{register.name}[{position}]"
        for register in program.qregs
        if register.ancilla
        for position, qubit in enumerate(register.bits)
    }


def ancilla_not_uncomputed(context: CheckContext) -> CheckResult:
    """S10: an ancilla is still entangled with qubits that a later gate makes interfere."""
    result = CheckResult()
    for execution, item, data, instructions in circuits_ran(context):
        declared = _declared(context.built_program(item))
        leaks = shadow.ancilla_leak(data, declared, context.budget)
        if leaks is None:
            continue
        result.saw(execution.at)
        if isinstance(leaks, Skip):
            result.skipped.append(leaks.reason)
            continue
        result.findings.extend(
            _finding(context, execution, item, leak, instructions[leak.position].name)
            for leak in leaks
        )
    return result


CHECKS = [("S10", ancilla_not_uncomputed)]
