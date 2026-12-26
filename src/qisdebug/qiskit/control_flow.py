"""Walking a circuit's control flow to find conditions that read bits nothing has written."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any, NamedTuple

LOOPS = frozenset({"while_loop", "for_loop"})


class EarlyCondition(NamedTuple):
    """A condition on bits not written yet.

    ``position`` is the instruction of the outermost circuit it is in,
    ``written_at`` the later one that first writes one of its bits (None when
    nothing does), and ``holds`` whether all-zero bits meet it (None when
    that is not worked out).
    """

    position: int
    name: str
    bits: list[int]
    written_at: int | None
    holds: bool | None


class Conditions(NamedTuple):
    """How many conditions on classical bits a circuit has, and those that read too early."""

    conditions: int
    early: list[EarlyCondition]


class _Condition(NamedTuple):
    position: int
    name: str
    bits: set[int]
    written: set[int]
    holds: bool | None


def _read_bits(source: Any) -> list[Any]:
    """Return the classical bits a condition, a switch target or an expression reads."""
    from qiskit.circuit import ClassicalRegister, Clbit
    from qiskit.circuit.classical import expr

    if isinstance(source, tuple):
        source = source[0]
    if isinstance(source, Clbit):
        return [source]
    if isinstance(source, ClassicalRegister):
        return list(source)
    if isinstance(source, expr.Expr):
        return [bit for var in expr.iter_vars(source) for bit in _read_bits(var.var)]
    return []


def _writes(circuit: Any, instruction: Any, outer: list[int]) -> set[int]:
    """Return the outer indices of the bits ``instruction`` of ``circuit`` may write."""
    operation = instruction.operation
    bits = [outer[circuit.find_bit(bit).index] for bit in instruction.clbits]
    blocks = getattr(operation, "blocks", None)
    if blocks:
        return {
            bit for block in blocks for inner in block.data for bit in _writes(block, inner, bits)
        }
    if operation.name == "store":
        return {outer[circuit.find_bit(bit).index] for bit in _read_bits(operation.lvalue)}
    return set() if operation.name == "barrier" else set(bits)


def _tested(circuit: Any, instruction: Any, outer: list[int]) -> tuple[set[int], bool | None]:
    """Return the outer indices of the bits a control-flow instruction tests.

    With them comes whether all-zero bits meet a ``(bits, value)`` condition.
    """
    source = getattr(instruction.operation, "condition", None)
    if source is None:
        source = getattr(instruction.operation, "target", None)
    bits = {outer[circuit.find_bit(bit).index] for bit in _read_bits(source)}
    return bits, int(source[1]) == 0 if isinstance(source, tuple) else None


def _conditions(
    circuit: Any, outer: list[int], written: set[int], top: int | None
) -> Iterator[_Condition]:
    """Yield every condition in ``circuit`` with the bits written before it; extend ``written``."""
    for index, instruction in enumerate(circuit.data):
        position = index if top is None else top
        operation = instruction.operation
        blocks = getattr(operation, "blocks", None)
        if blocks:
            bits = [outer[circuit.find_bit(bit).index] for bit in instruction.clbits]
            if operation.name in LOOPS:
                written |= _writes(circuit, instruction, outer)
            read, holds = _tested(circuit, instruction, outer)
            if read:
                yield _Condition(position, operation.name, read, set(written), holds)
            before = set(written)
            for block in blocks:
                inside = set(before)
                yield from _conditions(block, bits, inside, position)
                written |= inside
        else:
            written |= _writes(circuit, instruction, outer)


def walk(circuit: Any) -> Conditions:
    """Return the conditions of ``circuit`` that read only bits nothing has written yet."""
    outer = list(range(circuit.num_clbits))
    found = list(_conditions(circuit, outer, set(), None))
    early = []
    for condition in found:
        if condition.bits & condition.written:
            continue
        later = [
            index
            for index, instruction in enumerate(circuit.data)
            if index > condition.position
            and _writes(circuit, instruction, outer) & condition.bits
        ]
        early.append(
            EarlyCondition(
                position=condition.position,
                name=condition.name,
                bits=sorted(condition.bits),
                written_at=later[0] if later else None,
                holds=condition.holds,
            )
        )
    return Conditions(len(found), early)
