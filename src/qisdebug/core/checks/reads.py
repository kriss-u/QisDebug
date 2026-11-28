"""Reads check (group "Reading results", C1): a counts lookup that looks like a bit-order mistake.

**C1** fires when the user's code reads a counts key whose exact probability
is about zero while the same key with its bits reversed (within each
register) holds real probability. Qiskit writes count keys with classical bit
0 on the right, so reading ``"10"`` to mean "bit 0 is 1" is the classic
misread.
"""

from __future__ import annotations

from ..model import FindingTarget
from .base import CheckContext, CheckResult, Detail, make_finding

ZERO = 1e-9
MASS = 0.05


def _reverse_groups(key: str) -> str:
    return " ".join(group[::-1] for group in key.split(" "))


def bit_order_read(context: CheckContext) -> CheckResult:
    """C1: a counts key with no probability whose bit-reversed twin has plenty."""
    result = CheckResult()
    executions = {e.id: e for e in context.run.executions}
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
        result.saw(read.at)
        reversed_key = _reverse_groups(read.key)
        p_key = exact.get(read.key, 0.0)
        p_reversed = exact.get(reversed_key, 0.0)
        if reversed_key == read.key or p_key > ZERO or p_reversed < MASS:
            continue
        message = (
            f"`counts['{read.key}']` has ideal probability {p_key:.2f}, but the bit-reversed key "
            f"`'{reversed_key}'` has {p_reversed:.2f}; Qiskit writes classical bit 0 on the right"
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
        result.findings.append(make_finding("C1", "problem", message, read.at, detail))
    return result


CHECKS = [("C1", bit_order_read)]
