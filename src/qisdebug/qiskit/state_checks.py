"""Checks that read the exact state along a circuit that ran.

* **S8** a ``reset`` on a qubit entangled with others (warning): the reset
  acts like measuring it, so the superposition of the qubits it was
  entangled with is lost. Uncomputing the qubit first is what was meant.
* **S9** no gate before the circuit's first measurement changes the state
  (warning): every shot reads all zeros. Gates controlled by qubits still
  in ``|0⟩`` are the usual cause, so a circuit of single-qubit gates alone
  (a ``z`` on ``|0⟩`` shown on purpose) is not reported. Neither is one
  input of several: when the program also ran the same gates after ``x``
  gates that prepare another input, the all-zeros case is meant, and
  neither is a circuit run on a unitary simulator, where the unitary is
  what the program reads.

Both start from the all-zeros state and stop at the first measurement, so
they say nothing about a circuit after it measures.
"""

from __future__ import annotations

from collections.abc import Iterator

import numpy as np

from ..core.adapter import Amplitudes, Instruction, Skip
from ..core.checks import CheckContext, CheckResult, Detail, make_finding
from ..core.model import Execution, ExecItem, Finding, FindingTarget, Op, SourceLoc
from .equivalence import DYNAMIC, fresh_reset

PURE = 1 - 1e-9
SAME = 1 - 1e-9
NOT_GATES = frozenset({"barrier", "delay"})

Body = tuple[tuple[str, tuple[int, ...]], ...]


def circuits_ran(
    context: CheckContext,
) -> Iterator[tuple[Execution, ExecItem, str, list[Instruction]]]:
    """Yield each circuit that ran, as built, once: its run, bytes and instructions."""
    seen: set[str] = set()
    for execution, _, item in context.index.submitted_items():
        data = context.built_bytes(item)
        if data is None or data in seen:
            continue
        seen.add(data)
        instructions = context.adapter.instructions(data)
        if not isinstance(instructions, Skip):
            yield execution, item, data, instructions


def op_at(context: CheckContext, item: ExecItem, position: int) -> tuple[str, Op | None]:
    """Return the built program behind ``item`` and the recorded op at ``position`` in it."""
    logical = context.index.logical_ops(item)
    if logical is None:
        return item.program or "", None
    program, ops = logical
    return program, next((op for op in ops if op.index == position), None)


def _purity(state: Amplitudes, qubit: int) -> float:
    """Return the purity of one qubit's reduced state (1 when it is not entangled)."""
    width = int(np.log2(state.size))
    amplitudes = np.moveaxis(state.reshape([2] * width), width - 1 - qubit, 0).reshape(2, -1)
    reduced = amplitudes @ amplitudes.conj().T
    return float(np.real(np.trace(reduced @ reduced)))


def _first_resets(instructions: list[Instruction]) -> tuple[int, list[int]] | None:
    """Return where the first block of resets on already-used qubits starts, and its qubits.

    None when the circuit measures or branches before any such reset.
    """
    touched: set[int] = set()
    for position, instruction in enumerate(instructions):
        name = instruction.name
        if name in NOT_GATES or fresh_reset(name, instruction.qubits, touched):
            continue
        if name == "reset":
            qubits = []
            for following in instructions[position:]:
                if following.name != "reset":
                    break
                qubits.extend(following.qubits)
            return position, qubits
        if name == "measure" or name in DYNAMIC:
            return None
        touched.update(instruction.qubits)
    return None


def entangled_reset(context: CheckContext) -> CheckResult:
    """S8: a reset on a qubit entangled with others, which destroys their superposition."""
    result = CheckResult()
    for execution, item, data, instructions in circuits_ran(context):
        found = _first_resets(instructions)
        if found is None:
            continue
        position, qubits = found
        program, op = op_at(context, item, position)
        result.saw(op.at if op else execution.at)
        state = context.adapter.prefix_state(data, position, context.budget)
        if isinstance(state, Skip):
            result.skipped.append(state.reason)
            continue
        entangled = [q for q in qubits if _purity(state, q) < PURE]
        if not entangled:
            continue
        message = (
            f"`reset` on qubit {entangled[0]} while it is entangled with other qubits: "
            "the reset acts like measuring it, so their superposition is lost"
        )
        detail = Detail(
            next_step="Undo the gates that entangled it (uncompute) before the reset, "
            "or use a fresh qubit.",
            target=FindingTarget(program=program, op_start=position, op_end=position),
            evidence={"qubit": entangled[0]},
        )
        result.findings.append(
            make_finding("S8", "warning", message, op.at if op else execution.at, detail)
        )
    return result


def _gates_before_measuring(instructions: list[Instruction]) -> list[int] | None:
    """Return the positions of the circuit's gates, or None if a gate comes after a measurement.

    Only a circuit whose every gate comes before its first measurement (or
    first reset of a used qubit) can be said to do nothing.
    """
    gates: list[int] = []
    touched: set[int] = set()
    measured = False
    for position, instruction in enumerate(instructions):
        name = instruction.name
        if name in NOT_GATES or fresh_reset(name, instruction.qubits, touched):
            continue
        touched.update(instruction.qubits)
        if name == "measure" or name in DYNAMIC:
            measured = True
        elif measured:
            return None
        else:
            gates.append(position)
    return gates


def _changes(context: CheckContext, data: str, gates: list[int]) -> tuple[bool, str | None]:
    """Return whether any of ``gates`` changes the state, stepping from all zeros."""
    known: tuple[int, Amplitudes] | None = None
    for position in gates:
        before = context.adapter.evolve(data, known, position, context.budget, lambda: True)
        if isinstance(before, Skip):
            return False, before.reason
        after = context.adapter.evolve(
            data, (before.reached, before.amplitudes), position + 1, context.budget, lambda: True
        )
        if isinstance(after, Skip):
            return False, after.reason
        if abs(np.vdot(before.amplitudes, after.amplitudes)) < SAME:
            return True, None
        known = (after.reached, after.amplitudes)
    return False, None


def _controlled(name: str) -> bool:
    """Return whether a standard gate name is a controlled gate (``cx``, ``ccx``, ``mcx``)."""
    return name.startswith(("c", "mc"))


def _body(instructions: list[Instruction]) -> Body:
    """Return a circuit's gates other than ``x``: what it does once its input is prepared."""
    return tuple(
        (i.name, tuple(i.qubits)) for i in instructions if i.name != "x" and i.name not in NOT_GATES
    )


def _reads_unitary(execution: Execution) -> bool:
    """Return whether the run was on a unitary simulator, which returns the circuit's matrix."""
    backend = execution.backend
    return "unitary" in (backend.name or "") or backend.cls.endswith(".UnitarySimulator")


def _other_inputs(ran: list[tuple[Execution, ExecItem, str, list[Instruction]]]) -> set[Body]:
    """Return the gate bodies some circuit that ran used with ``x`` gates preparing an input."""
    return {
        _body(instructions)
        for _, _, _, instructions in ran
        if any(i.name == "x" for i in instructions)
    }


def _idle_candidate(instructions: list[Instruction], prepared: set[Body]) -> list[int] | None:
    """Return the gates S9 should test in a circuit, or None if it is not one S9 reports on."""
    gates = _gates_before_measuring(instructions)
    if not gates or all(len(instructions[p].qubits) < 2 for p in gates):
        return None
    if _body(instructions) in prepared:
        return None
    return gates


def _idle_finding(
    execution: Execution,
    program: str,
    at: SourceLoc | None,
    instructions: list[Instruction],
    gates: list[int],
) -> Finding:
    """Return the S9 finding for a circuit whose ``gates`` leave the state unchanged."""
    cause = (
        ", each controlled by a qubit still in |0⟩"
        if all(_controlled(instructions[p].name) for p in gates)
        else ""
    )
    message = (
        f"none of the circuit's {len(gates)} gate(s) changes its state{cause}, "
        "so every shot reads all zeros"
    )
    detail = Detail(
        related=[loc for loc in (execution.at,) if loc],
        next_step="Prepare the qubits first (an `h` or `x` on the controls), "
        "or check which qubits the gates act on.",
        target=FindingTarget(program=program, op_start=gates[0], op_end=gates[-1]),
        evidence={"gates": len(gates)},
    )
    return make_finding("S9", "warning", message, at, detail)


def idle_circuit(context: CheckContext) -> CheckResult:
    """S9: no gate before the first measurement changes the state, so every shot is all zeros."""
    result = CheckResult()
    ran = list(circuits_ran(context))
    prepared = _other_inputs(ran)
    for execution, item, data, instructions in ran:
        gates = _idle_candidate(instructions, prepared)
        if gates is None or _reads_unitary(execution):
            continue
        program, first = op_at(context, item, gates[0])
        at: SourceLoc | None = first.at if first else execution.at
        result.saw(at)
        changed, skipped = _changes(context, data, gates)
        if skipped is not None:
            result.skipped.append(skipped)
        elif not changed:
            result.findings.append(_idle_finding(execution, program, at, instructions, gates))
    return result


CHECKS = [("S8", entangled_reset), ("S9", idle_circuit)]
