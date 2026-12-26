"""Checks that read the exact state along a circuit that ran.

* **S8** a ``reset`` on a qubit entangled with others (warning): the reset
  acts like measuring it, so the superposition of the qubits it was
  entangled with is lost. Uncomputing the qubit first is what was meant.
* **S9** no gate before the circuit's first measurement changes the state
  (warning): every shot reads all zeros. Gates controlled by qubits still
  in ``|0⟩`` are the usual cause, so a circuit of single-qubit gates alone
  (a ``z`` on ``|0⟩`` shown on purpose) is not reported. Neither is one
  input of several: when the program also ran the same gates after ``x``
  gates that prepare another input, the all-zeros case is meant. Neither is
  one value of a sweep: the same circuit bound to other angles did change
  the state. Neither is a circuit run on a unitary simulator, where the unitary is
  what the program reads.
* **S11** a gate's ``ctrl_state`` is never met on any run, while the same
  state read in the other direction is (warning). ``ctrl_state`` strings
  are little-endian: the rightmost character is the first control, so
  ``MCXGate(2, ctrl_state="10")`` waits for qubit 0 = 0 and qubit 1 = 1.
  Only gates with two or more controls whose state reads differently
  reversed count, and a gate that acts on some run (a truth table tried on
  each input) is not reported, as S9 does.

All three start from the all-zeros state and stop at the first measurement, so
they say nothing about a circuit after it measures.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import NamedTuple

import numpy as np

from ..core.adapter import Amplitudes, Instruction, Skip
from ..core.checks import CheckContext, CheckResult, Detail, make_finding
from ..core.model import Execution, ExecItem, Finding, FindingTarget, Op, SourceLoc
from . import shadow
from .equivalence import DYNAMIC, fresh_reset

PURE = 1 - 1e-9
NEVER = 1e-9
MASS = 0.05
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


def _gates_only(instructions: list[Instruction], gates: list[int]) -> Body:
    """Return the names and qubits of ``gates``: what a sweep's circuits share."""
    return tuple((instructions[p].name, tuple(instructions[p].qubits)) for p in gates)


def _first_line(execution: Execution, first: Op | None) -> SourceLoc | None:
    """Return the line of the circuit's first gate, or of the run when it was not recorded."""
    return first.at if first is not None else execution.at


def _idle_finding(
    execution: Execution,
    first: tuple[str, Op | None],
    instructions: list[Instruction],
    gates: list[int],
) -> Finding:
    """Return the S9 finding for a circuit whose ``gates`` leave the state unchanged.

    ``first`` is the circuit and the recorded op of its first gate.
    """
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
        target=FindingTarget(program=first[0], op_start=gates[0], op_end=gates[-1]),
        evidence={"gates": len(gates)},
    )
    return make_finding("S9", "warning", message, _first_line(execution, first[1]), detail)


def idle_circuit(context: CheckContext) -> CheckResult:
    """S9: no gate before the first measurement changes the state, so every shot is all zeros."""
    result = CheckResult()
    ran = list(circuits_ran(context))
    prepared = _other_inputs(ran)
    idle: list[tuple[tuple[str, Body], Finding]] = []
    working: set[tuple[str, Body]] = set()
    for execution, item, data, instructions in ran:
        gates = _idle_candidate(instructions, prepared)
        if gates is None or _reads_unitary(execution):
            continue
        first = op_at(context, item, gates[0])
        result.saw(_first_line(execution, first[1]))
        changed, skipped = _changes(context, data, gates)
        if skipped is not None:
            result.skipped.append(skipped)
            continue
        swept = (context.index.origin(first[0]), _gates_only(instructions, gates))
        if changed:
            working.add(swept)
        else:
            idle.append((swept, _idle_finding(execution, first, instructions, gates)))
    result.findings.extend(found for swept, found in idle if swept not in working)
    return result


def _before_measuring(instructions: list[Instruction]) -> list[int]:
    """Return the positions of the gates before the circuit's first measurement or branch."""
    gates: list[int] = []
    touched: set[int] = set()
    for position, instruction in enumerate(instructions):
        name = instruction.name
        if name in NOT_GATES or fresh_reset(name, instruction.qubits, touched):
            continue
        if name == "measure" or name in DYNAMIC:
            break
        touched.update(instruction.qubits)
        gates.append(position)
    return gates


def _bits(state: int, count: int) -> str:
    """Return a control state as Qiskit's ``ctrl_state`` string: the first control rightmost."""
    return format(state, f"0{count}b")


def _spelled(controls: list[int], state: int) -> str:
    """Return what each control must read for ``state``, as "qubit 0=1, qubit 1=0"."""
    return ", ".join(f"qubit {qubit}={(state >> i) & 1}" for i, qubit in enumerate(controls))


def _met(amplitudes: Amplitudes, controls: list[int], state: int) -> float:
    """Return the probability that the controls hold ``state`` (qubit 0 is the lowest bit)."""
    indices = np.arange(amplitudes.size)
    holds = np.ones(amplitudes.size, dtype=bool)
    for i, qubit in enumerate(controls):
        holds &= ((indices >> qubit) & 1) == ((state >> i) & 1)
    return float((np.abs(amplitudes[holds]) ** 2).sum())


class _ControlRun(NamedTuple):
    """How one open-controlled gate fared on one run: whether it acted, and the finding if not."""

    acted: bool
    finding: Finding | None


def _reversed_finding(
    program: str, at: SourceLoc | None, position: int, control: shadow.OpenControl, chance: float
) -> Finding:
    """Return S11 for a gate whose control state, read the other way, holds with ``chance``."""
    count = len(control.controls)
    written = _bits(control.state, count)
    flipped = written[::-1]
    message = (
        f'`ctrl_state="{written}"` makes the gate act only when '
        f"{_spelled(control.controls, control.state)}, which never happens, so it never acts; "
        f'`"{flipped}"` ({_spelled(control.controls, int(flipped, 2))}) holds with probability '
        f"{chance:.2f}. `ctrl_state` strings are little-endian: the rightmost character is the "
        f"first control (qubit {control.controls[0]})"
    )
    detail = Detail(
        next_step=f'If you meant {_spelled(control.controls, int(flipped, 2))}, write '
        f'`ctrl_state="{flipped}"`.',
        target=FindingTarget(program=program, op_start=position, op_end=position),
        evidence={"ctrl_state": written, "reversed": flipped, "p_reversed": chance},
    )
    return make_finding("S11", "warning", message, at, detail)


GateKey = tuple[str, tuple[int, ...], int]


def _open_gates(
    instructions: list[Instruction], opened: dict[int, shadow.OpenControl]
) -> list[int]:
    """Return the gates before the first measurement whose control state differs reversed."""
    gates = []
    for position in _before_measuring(instructions):
        control = opened.get(position)
        if control is None or len(control.controls) < 2:
            continue
        written = _bits(control.state, len(control.controls))
        if written != written[::-1]:
            gates.append(position)
    return gates


def _key(gate: Instruction, control: shadow.OpenControl) -> GateKey:
    """Return what identifies a gate across runs: its name, qubits and control state."""
    return gate.name, tuple(gate.qubits), control.state


class _Chances(NamedTuple):
    """How likely a gate's controls are to hold its control state, and that state reversed."""

    written: float
    reversed: float


def _chances(
    context: CheckContext, data: str, position: int, control: shadow.OpenControl
) -> _Chances | Skip:
    """Return the chances the controls hold the gate's state, as written and reversed."""
    amplitudes = context.adapter.prefix_state(data, position, context.budget)
    if isinstance(amplitudes, Skip):
        return amplitudes
    flipped = int(_bits(control.state, len(control.controls))[::-1], 2)
    return _Chances(
        _met(amplitudes, control.controls, control.state),
        _met(amplitudes, control.controls, flipped),
    )


def _control_runs(
    context: CheckContext,
    result: CheckResult,
    ran: list[tuple[Execution, ExecItem, str, list[Instruction]]],
) -> Iterator[tuple[GateKey, _ControlRun]]:
    """Yield each open-controlled gate that ran, keyed by name, qubits and state, and its run."""
    for execution, item, data, instructions in ran:
        if _reads_unitary(execution):
            continue
        opened = shadow.open_controls(data)
        if isinstance(opened, Skip):
            result.skipped.append(opened.reason)
            continue
        for position in _open_gates(instructions, opened):
            program, op = op_at(context, item, position)
            at = op.at if op else execution.at
            result.saw(at)
            chances = _chances(context, data, position, opened[position])
            if isinstance(chances, Skip):
                result.skipped.append(chances.reason)
                continue
            if chances.written > NEVER:
                yield _key(instructions[position], opened[position]), _ControlRun(True, None)
            elif chances.reversed > MASS:
                finding = _reversed_finding(
                    program, at, position, opened[position], chances.reversed
                )
                yield _key(instructions[position], opened[position]), _ControlRun(False, finding)


def reversed_control_state(context: CheckContext) -> CheckResult:
    """S11: a ``ctrl_state`` never met on any run, while the same state reversed is."""
    result = CheckResult()
    acted: set[GateKey] = set()
    findings: dict[GateKey, Finding] = {}
    for key, run in _control_runs(context, result, list(circuits_ran(context))):
        if run.acted:
            acted.add(key)
        elif run.finding is not None:
            findings.setdefault(key, run.finding)
    result.findings.extend(f for key, f in findings.items() if key not in acted)
    return result


CHECKS = [("S8", entangled_reset), ("S9", idle_circuit), ("S11", reversed_control_state)]
