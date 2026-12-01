"""Checks that need Qiskit semantics: layouts and targets.

* **S7** an Estimator observable not mapped with ``apply_layout`` after a
  transpile that moved qubits (problem)
* **P2** a circuit transpiled for one target and run on a backend with
  another: it uses qubit pairs or gates the backend does not have (problem),
  or the two targets simply differ (warning). Backends are compared by their
  coupling maps and basis gates, never by name, because device-like backends
  often share a name.
* **P5** the circuit a transpile returned does not do what the circuit it
  was given does (problem), with the first pass after which it differs.
  See :mod:`.equivalence` for what "does the same" means.
"""

from __future__ import annotations

import re

from ..core.adapter import Skip
from ..core.checks import CheckContext, CheckResult, Detail, make_finding
from ..core.checks.base import Evidence
from ..core.model import (
    ComparedWith,
    Execution,
    ExecItem,
    Finding,
    FindingTarget,
    Layout,
    Target,
    Transpile,
)
from . import shadow

NOT_GATES = frozenset({"measure", "barrier", "delay", "reset"})


def _moved(layout: Layout | None, width: int) -> bool:
    if layout is None:
        return False
    identity = list(range(len(layout.initial)))
    return (
        layout.initial != identity
        or (layout.final is not None and layout.final != identity)
        or width > layout.input_qubits
    )


def unmapped_observable(context: CheckContext) -> CheckResult:
    """S7: an observable passed unmapped to a transpiled circuit whose qubits moved."""
    result = CheckResult()
    for execution in context.run.executions:
        if execution.kind != "estimator":
            continue
        for item in execution.items:
            transpile = context.index.transpile_of(item.program)
            if transpile is None or item.observables_layout_applied is None:
                continue
            result.saw(execution.at)
            program = context.index.programs.get(transpile.output or "")
            width = program.num_qubits if program else 0
            if item.observables_layout_applied or not _moved(transpile.layout, width):
                continue
            layout = transpile.layout
            placed = layout.initial if layout else []
            message = (
                "the observable was passed without `apply_layout`, but transpiling placed virtual "
                f"qubits on physical qubits {placed}; the estimator measured the wrong qubits"
            )
            detail = Detail(
                related=[loc for loc in (transpile.at,) if loc],
                next_step="Pass `observable.apply_layout(isa_circuit.layout)`.",
                target=FindingTarget(program=item.program or "", stage="transpiled"),
                evidence={"initial_layout": [str(i) for i in layout.initial] if layout else []},
            )
            result.findings.append(make_finding("S7", "problem", message, execution.at, detail))
    return result


def _pairs(item: ExecItem) -> tuple[set[frozenset[int]], set[str]] | None:
    if item.circuit_b64 is None:
        return None
    found = shadow.gate_usage(item.circuit_b64, NOT_GATES)
    return None if isinstance(found, Skip) else found


def _undirected(target: Target) -> set[frozenset[int]] | None:
    return None if target.coupling is None else {frozenset(edge) for edge in target.coupling}


def target_mismatch(context: CheckContext) -> CheckResult:
    """P2: what was transpiled for and what it ran on disagree."""
    result = CheckResult()
    for execution in context.run.executions:
        backend_target = execution.backend.target
        for item in execution.items:
            transpile = context.index.transpile_of(item.program)
            if transpile is None or transpile.target is None or backend_target is None:
                continue
            result.saw(execution.at)
            finding = _mismatch(execution, item, transpile, backend_target)
            if finding is not None:
                result.findings.append(finding)
    return result


def _unsupported(item: ExecItem, backend: Target) -> tuple[list[tuple[int, ...]], list[str]]:
    """Return the qubit pairs and gates the executed circuit uses that ``backend`` lacks."""
    used = _pairs(item)
    if used is None:
        return [], []
    pairs, names = used
    coupling = _undirected(backend)
    missing_pairs = (
        sorted(tuple(sorted(p)) for p in pairs - coupling) if coupling is not None else []
    )
    missing_gates = sorted(names - set(backend.basis)) if backend.basis else []
    return missing_pairs, missing_gates


def _short_class(cls: str) -> str:
    """Drop module paths from a class name: ``Sampler(pkg.Fake)`` reads ``Sampler(Fake)``."""
    return re.sub(r"[A-Za-z_][\w]*\.(?=[A-Za-z_])", "", cls)


def _mismatch(
    execution: Execution, item: ExecItem, transpile: Transpile, backend: Target
) -> Finding | None:
    detail = Detail(
        related=[loc for loc in (transpile.at,) if loc],
        next_step="Transpile for the backend you run on: `transpile(circuit, backend)`.",
        target=FindingTarget(program=item.program or "", stage="executed"),
    )
    missing_pairs, missing_gates = _unsupported(item, backend)
    if missing_pairs or missing_gates:
        parts = []
        if missing_pairs:
            parts.append(f"qubit pairs {missing_pairs} it does not couple")
        if missing_gates:
            parts.append(f"gates {missing_gates} it does not support")
        backend_name = _short_class(execution.backend.cls)
        message = (
            f"the circuit was transpiled for a different target than {backend_name}, "
            f"and uses {' and '.join(parts)}"
        )
        detail.evidence = {
            "missing_pairs": [str(p) for p in missing_pairs],
            "missing_gates": missing_gates,
        }
        return make_finding("P2", "problem", message, execution.at, detail)
    source = transpile.target
    # A backend without a coupling map (Qiskit's BasicSimulator, AerSimulator,
    # any ideal simulator) runs whatever gates it supports on any qubits, and
    # running a device-transpiled circuit on one is ordinary practice.
    if source is None or backend.coupling is None:
        return None
    basis_differs = bool(source.basis and backend.basis and set(source.basis) != set(backend.basis))
    if _undirected(source) != _undirected(backend) or basis_differs:
        message = (
            "the circuit was transpiled for a target whose coupling map or basis differs "
            "from the backend it ran on"
        )
        return make_finding("P2", "warning", message, execution.at, detail)
    return None


# Passes that legitimately relabel or widen the circuit: a snapshot after one
# is compared with what follows it, never with what came before.
RELABELLING_PASSES = frozenset(
    {
        "ApplyLayout",
        "SabreLayout",
        "SabreSwap",
        "BasicSwap",
        "LookaheadSwap",
        "StochasticSwap",
        "ElidePermutations",
        "StarPreRouting",
        "FullAncillaAllocation",
        "EnlargeWithAncilla",
    }
)


def transpile_equivalence(context: CheckContext) -> CheckResult:
    """P5: a transpile whose output does not do what its input does."""
    result = CheckResult()
    for transpile in context.run.transpiles:
        if transpile.input_b64 is None or transpile.output_b64 is None:
            continue
        verdict = shadow.transpile_equivalence(
            transpile.input_b64, transpile.output_b64, context.budget
        )
        if isinstance(verdict, Skip):
            result.skipped.append(verdict.reason)
            continue
        result.saw(transpile.at)
        if not verdict.equivalent:
            result.findings.append(_not_equivalent(context, transpile, verdict.difference))
    return result


def _not_equivalent(context: CheckContext, transpile: Transpile, difference: str) -> Finding:
    """Build the P5 finding, naming the first pass after which the circuit differs."""
    culprits = _first_bad_pass(context, transpile)
    message = f"the transpiled circuit does not do what the circuit given to it does: {difference}"
    evidence: dict[str, Evidence] = {"difference": difference}
    total = len(transpile.passes)
    if len(culprits) == 1:
        name, position = culprits[0]
        message += f"; it first differs after the pass `{name}` (pass {position} of {total})"
        evidence.update({"pass": name, "pass_index": position})
        step = f"Transpile without `{name}` and compare; if you wrote it, check what it does."
    elif culprits:
        names = ", ".join(f"`{name}`" for name, _ in culprits)
        message += f"; it changes at one of the layout and routing passes {names}"
        evidence["passes"] = ", ".join(name for name, _ in culprits)
        step = "Check any custom layout or routing pass, and the layout you passed in."
    else:
        step = "Keep pass snapshots (`Config(transpile_snapshots='changed')`) to find the pass."
    detail = Detail(
        next_step=step,
        target=FindingTarget(
            program=transpile.output or "",
            stage="transpiled",
            compared_with=ComparedWith(
                label="as built", program=transpile.input, length=transpile.input_version
            ),
        ),
        evidence=evidence,
    )
    return make_finding("P5", "problem", message, transpile.at, detail)


def _first_bad_pass(context: CheckContext, transpile: Transpile) -> list[tuple[str, int]]:
    """Return the pass (name, 1-based position) after which the circuit first differs.

    The snapshots kept for passes that changed the circuit are split into
    stretches at relabelling passes (layout, routing). Within a stretch every
    snapshot should do what its first one does, so a binary search finds
    the first that does not. If every stretch holds together, the change
    happened at one of the relabelling passes, and all of them are returned
    (a snapshot on new qubits cannot be compared with one on the old).
    Without snapshots the list is empty.
    """
    snapshots = [(0, "the input", transpile.input_b64 or "")] + [
        (n, p.name, p.circuit_b64) for n, p in enumerate(transpile.passes, 1) if p.circuit_b64
    ]
    if len(snapshots) < 2:
        return []
    stretches: list[list[tuple[int, str, str]]] = [[snapshots[0]]]
    for snapshot in snapshots[1:]:
        if snapshot[1] in RELABELLING_PASSES:
            stretches.append([snapshot])
        else:
            stretches[-1].append(snapshot)

    def same(first: str, second: str) -> bool:
        verdict = shadow.transpile_equivalence(first, second, context.budget, use_layout=False)
        return isinstance(verdict, Skip) or verdict.equivalent

    for stretch in stretches:
        head = stretch[0][2]
        if len(stretch) < 2 or same(head, stretch[-1][2]):
            continue
        low, high = 1, len(stretch) - 1
        while low < high:
            middle = (low + high) // 2
            if same(head, stretch[middle][2]):
                low = middle + 1
            else:
                high = middle
        return [(stretch[low][1], stretch[low][0])]
    return [(stretch[0][1], stretch[0][0]) for stretch in stretches[1:]]


CHECKS = [("S7", unmapped_observable), ("P2", target_mismatch), ("P5", transpile_equivalence)]
