"""Reads check (group "Reading results", C1): a counts lookup that looks like a bit-order mistake.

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
"""

from __future__ import annotations

from collections import defaultdict
from typing import NamedTuple

from ..model import ExecItem, Execution, Finding, FindingTarget, Read, Register
from .base import CheckContext, CheckResult, Detail, make_finding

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
            result.skipped.append("noisy or non-ideal backend")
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


CHECKS = [("C1", bit_order_read)]
