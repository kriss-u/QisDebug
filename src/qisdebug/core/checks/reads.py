"""Reads checks (group "Reading results"): how the user's code reads a run's results.

**C1** warns when the user's code reads a counts key whose exact probability
is about zero while the same key with its bits reversed (within each
register) holds real probability. Qiskit's count keys are little-endian, read
right to left: the rightmost character is classical bit 0, so reading
``"10"`` to mean "bit 0 is 1" is the classic misread. The message decodes the
key the user probably meant, bit by bit, with the circuit's register names.

It is a warning, not a problem, because a lookup alone cannot show intent:
checking on purpose that an impossible outcome never happened reads the
same key. Code that also reads the reversed key on the same result is
reading both, for example printing every outcome, and gets no warning.

A Sampler read can name one classical register (``data.meas.get_counts()``),
whose keys hold only that register, or join every register without spaces
(``join_data()``); the exact distribution is put in the same form first.

**C2** warns when the user's code reads ``get_statevector()`` from a run of
a circuit that measures. The simulator collapses the state at each
measurement, so the vector returned is one random outcome's state, not the
superposition built before them: a Bell state measured and then plotted
shows ``|00⟩`` or ``|11⟩``, a different one each run. When the measured
outcome is certain (an ``x`` then a measurement) collapse changes nothing,
and nothing is reported. Neither is a lesson about collapse: when the
program also read the state of the same circuit without its measurements,
the collapsed state is the point.

**C3** reports a counts lookup whose key no outcome can have: its width or
its spaces do not match the keys the result holds, so the lookup is 0 (or
raises ``KeyError``) whatever the circuit does. ``Counts`` from
``backend.run`` puts a space between registers, last register first, so
with two registers ``counts['11']`` never matches ``'1 1'``; after
``measure_all()`` over an existing register every key is ``'xx xx'``.
``join_data()`` keys have no spaces, and one register's keys hold only that
register. The message gives the form the keys take. A key of the right form
that needs a 1 on a classical bit no instruction writes can never match
either: that bit reads 0 in every shot (``QuantumCircuit(3, 3)`` measuring
two qubits, then ``counts['111']``).
"""

from __future__ import annotations

import re
from collections import defaultdict
from typing import NamedTuple

import numpy as np

from ..adapter import Amplitudes, Instruction, Skip
from ..model import (
    ExecItem,
    Execution,
    Finding,
    FindingTarget,
    Program,
    Read,
    Register,
    StateRead,
)
from .base import NOISY_REASON, CheckContext, CheckResult, Detail, make_finding

ZERO = 1e-9
MASS = 0.05


class _Shape(NamedTuple):
    """The exact distribution keyed as a read is, and its registers left to right in a key."""

    probabilities: dict[str, float]
    widths: list[int]
    names: list[str]


def _groups(key: str, widths: list[int]) -> list[str] | None:
    """Split ``key`` into registers, left to right: at spaces, or by ``widths`` when joined."""
    if " " in key:
        return key.split(" ")
    groups, start = [], 0
    for width in widths:
        groups.append(key[start : start + width])
        start += width
    return groups if start == len(key) else None


def _decode(key: str, shape: _Shape) -> str | None:
    """Spell ``key`` out bit by bit, as "meas[0]=1, meas[1]=1, meas[2]=0"."""
    groups = _groups(key, shape.widths)
    if groups is None or len(groups) != len(shape.names):
        return None
    return ", ".join(
        f"{name}[{index}]={bit}"
        for name, group in zip(shape.names, groups)
        for index, bit in enumerate(reversed(group))
    )


def _reverse_groups(key: str, widths: list[int]) -> str:
    """Reverse ``key`` within each register: split at spaces, or by ``widths`` when joined."""
    if " " in key:
        return " ".join(group[::-1] for group in key.split(" "))
    parts, start = [], 0
    for width in widths:
        parts.append(key[start : start + width][::-1])
        start += width
    return "".join(parts) if start == len(key) else key


def _as_read(exact: dict[str, float], read: Read, cregs: list[Register]) -> _Shape | None:
    """Return ``exact`` keyed as ``read`` is, with the registers a key holds, left to right.

    Exact keys put the last register first, with a space between registers.
    None means the read's register is not one of the circuit's.
    """
    names = [register.name for register in cregs]
    if read.creg is None:
        widths = [len(group) for group in next(iter(exact), "").split(" ")]
        in_key = names[::-1] if len(names) == len(widths) else []
        if " " in read.key or not any(" " in key for key in exact):
            return _Shape(exact, widths, in_key)
        joined: dict[str, float] = defaultdict(float)
        for key, probability in exact.items():
            joined[key.replace(" ", "")] += probability
        return _Shape(dict(joined), widths, in_key)
    if read.creg not in names:
        return None
    group = len(names) - 1 - names.index(read.creg)
    marginal: dict[str, float] = defaultdict(float)
    for key, probability in exact.items():
        groups = key.split(" ")
        if len(groups) != len(names):
            return None
        marginal[groups[group]] += probability
    return _Shape(dict(marginal), [len(cregs[names.index(read.creg)].bits)], [read.creg])


def _misread(read: Read, execution: Execution, item: ExecItem, shape: _Shape) -> Finding | None:
    """Return C1 for ``read`` if its key has no probability and its reverse has plenty."""
    reversed_key = _reverse_groups(read.key, shape.widths)
    p_key = shape.probabilities.get(read.key, 0.0)
    p_reversed = shape.probabilities.get(reversed_key, 0.0)
    if reversed_key == read.key or p_key > ZERO or p_reversed < MASS:
        return None
    source = f" (register `{read.creg}`)" if read.creg else ""
    decoded = _decode(reversed_key, shape)
    meaning = (
        f"`'{reversed_key}'` means {decoded}"
        if decoded
        else "the rightmost character is classical bit 0"
    )
    message = (
        f"`counts['{read.key}']`{source} can never occur, but `'{reversed_key}'` has ideal "
        f"probability {p_reversed:.2f}: did you mean `'{reversed_key}'`? Qiskit count keys "
        f"are little-endian, read right to left: {meaning}"
    )
    detail = Detail(
        related=[loc for loc in (execution.at,) if loc],
        next_step=f"If you meant bit 0 = {read.key[0]}, read `counts['{reversed_key}']`.",
        target=FindingTarget(program=item.program or "", stage="executed"),
        evidence={
            "key": read.key,
            "reversed": reversed_key,
            "p_key": p_key,
            "p_reversed": p_reversed,
        },
    )
    return make_finding("C1", "warning", message, read.at, detail)


def bit_order_read(context: CheckContext) -> CheckResult:
    """C1: a counts key with no probability whose bit-reversed twin has plenty."""
    result = CheckResult()
    executions = {e.id: e for e in context.run.executions}
    read_keys: dict[tuple[str, int, str | None], set[str]] = defaultdict(set)
    for read in context.run.reads:
        read_keys[(read.execution, read.item, read.creg)].add(read.key)
    for read in context.run.reads:
        execution = executions.get(read.execution)
        if execution is None or read.item >= len(execution.items):
            continue
        if not execution.backend.ideal:
            result.skipped.append(NOISY_REASON)
            continue
        item = execution.items[read.item]
        exact = context.exact_distribution(item.circuit_b64, item.parameter_values)
        if isinstance(exact, str):
            result.skipped.append(exact)
            continue
        program = context.index.programs.get(item.program or "")
        shaped = _as_read(exact, read, program.cregs if program is not None else [])
        if shaped is None:
            continue
        result.saw(read.at)
        also_read = read_keys[(read.execution, read.item, read.creg)]
        if _reverse_groups(read.key, shaped.widths) in also_read:
            continue
        finding = _misread(read, execution, item, shaped)
        if finding is not None:
            result.findings.append(finding)
    return result


NOT_STATE = frozenset({"measure", "barrier"})
DYNAMIC_REASON = "dynamic circuit (a gate after a measurement, before the state is read)"

Body = tuple[tuple[str, tuple[int, ...], tuple[float | str, ...]], ...]


def _body(instructions: list[Instruction]) -> Body:
    """Return a circuit's instructions other than measurements, barriers and saves."""
    return tuple(
        (i.name, tuple(i.qubits), tuple(i.params))
        for i in instructions
        if i.name not in NOT_STATE and not i.name.startswith("save_")
    )


def _read_circuits(
    context: CheckContext,
) -> list[tuple[StateRead, Execution, ExecItem, list[Instruction] | str]]:
    """Return each distinct statevector read with its run, item and that item's instructions."""
    executions = {e.id: e for e in context.run.executions}
    found = []
    seen: set[tuple[str, int, str, int]] = set()
    for read in context.run.state_reads:
        execution = executions.get(read.execution)
        key = (read.execution, read.item, read.at.file, read.at.line)
        if execution is None or read.item >= len(execution.items) or key in seen:
            continue
        seen.add(key)
        item = execution.items[read.item]
        instructions: list[Instruction] | Skip | str = (
            context.adapter.instructions(item.circuit_b64)
            if item.circuit_b64 is not None
            else "circuit bytes were not recorded"
        )
        if isinstance(instructions, Skip):
            instructions = instructions.reason
        found.append((read, execution, item, instructions))
    return found


class _Collapse(NamedTuple):
    """Where the measurements that collapse a read state are, and which qubits they measure."""

    first: int
    qubits: list[int]


def _collapse(instructions: list[Instruction]) -> _Collapse | str | None:
    """Return the measurements before the state is saved, a reason to skip, or None if none.

    The state read is the one at the circuit's first ``save_*`` instruction,
    or at its end without one (Aer's legacy statevector simulator).
    """
    saved = next(
        (p for p, i in enumerate(instructions) if i.name.startswith("save_")), len(instructions)
    )
    measured = [p for p in range(saved) if instructions[p].name == "measure"]
    if not measured:
        return None
    if any(instructions[p].name not in NOT_STATE for p in range(measured[0], saved)):
        return DYNAMIC_REASON
    qubits = sorted({q for p in measured for q in instructions[p].qubits})
    return _Collapse(measured[0], qubits)


def _ones(state: Amplitudes, qubits: list[int]) -> dict[int, float]:
    """Return each qubit's probability of reading 1 in ``state`` (qubit 0 is the lowest bit)."""
    probabilities = np.abs(state) ** 2
    indices = np.arange(state.size)
    return {q: float(probabilities[(indices >> q) & 1 == 1].sum()) for q in qubits}


def _collapsed(
    read: StateRead, execution: Execution, item: ExecItem, uncertain: dict[int, float]
) -> Finding:
    """Return C2 for a statevector read after measuring the ``uncertain`` qubits."""
    qubit, chance = next(iter(uncertain.items()))
    which = ", ".join(map(str, uncertain))
    message = (
        f"`get_statevector()` reads the state after the circuit measures qubit(s) {which}, "
        f"which were in superposition (qubit {qubit} reads 1 with probability {chance:.2f}): "
        "the measurements collapse the state, so the vector returned belongs to whichever "
        "outcome came up, not to the superposition before them, and it can differ from run "
        "to run"
    )
    detail = Detail(
        related=[loc for loc in (execution.at,) if loc],
        next_step="To read the state before the measurements, save it before them "
        "(`qc.save_statevector()` ahead of `measure`), or run a copy without them "
        "(`qc.remove_final_measurements(inplace=False)`); keep the measurements for counts.",
        target=FindingTarget(program=item.program or "", stage="executed"),
        evidence={"qubits": [str(q) for q in uncertain]},
    )
    return make_finding("C2", "warning", message, read.at, detail)


def statevector_after_measure(context: CheckContext) -> CheckResult:
    """C2: a statevector read from a circuit that measures, so it is one collapsed outcome."""
    result = CheckResult()
    reads = _read_circuits(context)
    unmeasured = {
        _body(instructions)
        for _, _, _, instructions in reads
        if not isinstance(instructions, str)
        and not any(i.name == "measure" for i in instructions)
    }
    for read, execution, item, instructions in reads:
        if isinstance(instructions, str):
            result.skipped.append(instructions)
            continue
        if not execution.backend.ideal:
            result.skipped.append(NOISY_REASON)
            continue
        result.saw(read.at)
        collapse = _collapse(instructions)
        if collapse is None or _body(instructions) in unmeasured:
            continue
        if isinstance(collapse, str):
            result.skipped.append(collapse)
            continue
        state = context.adapter.prefix_state(item.circuit_b64 or "", collapse.first, context.budget)
        if isinstance(state, Skip):
            result.skipped.append(state.reason)
            continue
        ones = _ones(state, collapse.qubits)
        uncertain = {q: p for q, p in ones.items() if ZERO < p < 1 - ZERO}
        if uncertain:
            result.findings.append(_collapsed(read, execution, item, uncertain))
    return result


class _KeyForm(NamedTuple):
    """The form every counts key of a read takes: its registers left to right, and the separator."""

    names: list[str]
    widths: list[int]
    separator: str
    slots: list[tuple[str, int]]

    def matches(self, key: str) -> bool:
        """Return whether ``key`` has this form."""
        groups = key.split(self.separator) if self.separator else [key]
        return len(groups) == len(self.widths) and all(
            re.fullmatch(f"[01]{{{width}}}", group) for group, width in zip(groups, self.widths)
        )

    def template(self) -> str:
        """Return a key of this form with every bit shown as ``b``, as ``'bb bb'``."""
        return self.separator.join("b" * width for width in self.widths)

    def spelled(self) -> str:
        """Return what a key holds, left to right: "`meas` (2 bits), a space, then `c` (2 bits)"."""
        parts = [
            f"`{name}` ({width} bit{'s' * (width > 1)})"
            for name, width in zip(self.names, self.widths)
        ]
        return (", a space, then " if self.separator else ", then ").join(parts)

    def needs(self, key: str, written: set[int], clbits: dict[tuple[str, int], int]) -> list[str]:
        """Return the bits ``key`` needs to read 1 that no instruction writes, as ``c[2]``."""
        characters = key.replace(self.separator, "") if self.separator else key
        return [
            f"{name}[{position}]"
            for character, (name, position) in zip(characters, self.slots)
            if character == "1" and clbits.get((name, position)) not in written
        ]

    def reshaped(self, key: str) -> str | None:
        """Return ``key`` with its bits regrouped into this form, if it has that many bits."""
        bits = key.replace(" ", "")
        if len(bits) != sum(self.widths) or not self.separator:
            return None
        groups, start = [], 0
        for width in self.widths:
            groups.append(bits[start : start + width])
            start += width
        candidate = self.separator.join(groups)
        return candidate if self.matches(candidate) and candidate != key else None


def _key_form(read: Read, execution: Execution, program: Program) -> _KeyForm | None:
    """Return the form of every key the read's counts hold, or None if it cannot be told.

    ``Counts`` from ``backend.run`` holds every register, the last one first,
    with a space between them; ``join_data()`` joins them without spaces;
    one register's counts hold that register alone.
    """
    cregs = program.cregs
    if (
        not cregs
        or any(not register.bits for register in cregs)
        or sum(len(register.bits) for register in cregs) != program.num_clbits
    ):
        return None
    if read.creg is not None:
        cregs = [r for r in cregs if r.name == read.creg]
        if not cregs:
            return None
        return _KeyForm([read.creg], [len(cregs[0].bits)], "", _slots(cregs))
    names = [register.name for register in reversed(cregs)]
    widths = [len(register.bits) for register in reversed(cregs)]
    if execution.kind == "backend":
        return _KeyForm(names, widths, " ", _slots(cregs))
    if execution.kind == "sampler":
        return _KeyForm(names, [sum(widths)], "", _slots(cregs))
    return None


def _slots(cregs: list[Register]) -> list[tuple[str, int]]:
    """Return the register bit each character of a key stands for, left to right.

    The last register comes first, and within a register the rightmost
    character is its bit 0.
    """
    return [
        (register.name, position)
        for register in reversed(cregs)
        for position in reversed(range(len(register.bits)))
    ]


def _impossible_key(read: Read, execution: Execution, item: ExecItem, form: _KeyForm) -> Finding:
    """Return C3 for a lookup of ``read.key``, which no key of the form ``form`` can equal."""
    source = f" (register `{read.creg}`)" if read.creg else ""
    reshaped = form.reshaped(read.key)
    meant = f" Did you mean `'{reshaped}'`?" if reshaped else ""
    message = (
        f"`counts['{read.key}']`{source} can never match: each key holds {form.spelled()}, "
        f"as `'{form.template()}'`, so this lookup is 0 whatever the circuit does.{meant}"
    )
    detail = Detail(
        related=[loc for loc in (execution.at,) if loc],
        next_step=(
            f"Read `counts['{reshaped}']`."
            if reshaped
            else f"Look keys up in the form `'{form.template()}'`; print `counts` to see them."
        ),
        target=FindingTarget(program=item.program or "", stage="executed"),
        evidence={"key": read.key, "form": form.template()},
    )
    return make_finding("C3", "problem", message, read.at, detail)


def _never_set(
    read: Read, execution: Execution, item: ExecItem, unwritten: list[str]
) -> Finding:
    """Return C3 for a lookup of ``read.key``, which needs ``unwritten`` bits to read 1."""
    which = ", ".join(f"`{bit}`" for bit in unwritten)
    message = (
        f"`counts['{read.key}']` can never match: it needs {which} to read 1, but nothing "
        "measures into "
        + ("that bit" if len(unwritten) == 1 else "those bits")
        + ", so it reads 0 in every shot and this lookup is 0 whatever the circuit does"
    )
    detail = Detail(
        related=[loc for loc in (execution.at,) if loc],
        next_step=f"Measure a qubit into {which}, or read a key with 0 there.",
        target=FindingTarget(program=item.program or "", stage="executed"),
        evidence={"key": read.key, "unwritten": unwritten},
    )
    return make_finding("C3", "problem", message, read.at, detail)


def _written(
    context: CheckContext, item: ExecItem, cache: dict[str, set[int] | None]
) -> set[int] | None:
    """Return the classical bits some instruction of the circuit that ran writes."""
    data = item.circuit_b64
    if data is None:
        return None
    if data not in cache:
        instructions = context.adapter.instructions(data)
        cache[data] = (
            None
            if isinstance(instructions, Skip)
            else {clbit for instruction in instructions for clbit in instruction.clbits}
        )
    return cache[data]


class _Lookup(NamedTuple):
    """A counts read with the run and item it read from, and the form of their keys."""

    read: Read
    execution: Execution
    item: ExecItem
    form: _KeyForm


def _impossible(
    context: CheckContext, lookup: _Lookup, cache: dict[str, set[int] | None]
) -> Finding | None:
    """Return C3 for a lookup whose key has the wrong form or needs a bit nothing writes."""
    read, execution, item, form = lookup
    if not form.matches(read.key):
        return _impossible_key(read, execution, item, form)
    program = context.index.programs.get(item.program or "")
    written = _written(context, item, cache)
    if program is None or written is None:
        return None
    clbits = {
        (register.name, position): clbit
        for register in program.cregs
        for position, clbit in enumerate(register.bits)
    }
    unwritten = form.needs(read.key, written, clbits)
    return _never_set(read, execution, item, unwritten) if unwritten else None


def impossible_key(context: CheckContext) -> CheckResult:
    """C3: a counts key no outcome can have: the wrong width or spaces, or a 1 nothing writes."""
    result = CheckResult()
    executions = {e.id: e for e in context.run.executions}
    reported: set[tuple[str, int, str]] = set()
    cache: dict[str, set[int] | None] = {}
    for read in context.run.reads:
        execution = executions.get(read.execution)
        if execution is None or read.item >= len(execution.items):
            continue
        item = execution.items[read.item]
        program = context.index.programs.get(item.program or "")
        form = _key_form(read, execution, program) if program is not None else None
        if form is None:
            continue
        result.saw(read.at)
        where = (read.at.file, read.at.line, read.key)
        if where in reported:
            continue
        finding = _impossible(context, _Lookup(read, execution, item, form), cache)
        if finding is not None:
            reported.add(where)
            result.findings.append(finding)
    return result


CHECKS = [
    ("C1", bit_order_read),
    ("C2", statevector_after_measure),
    ("C3", impossible_key),
]
