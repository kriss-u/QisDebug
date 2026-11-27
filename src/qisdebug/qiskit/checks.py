"""Checks that need Qiskit semantics: layouts and targets.

* **R7** an Estimator observable not mapped with ``apply_layout`` after a
  transpile that moved qubits (problem)
* **R9** a circuit transpiled for one target and run on a backend with
  another: it uses qubit pairs or gates the backend does not have (problem),
  or the two targets simply differ (warning). Backends are compared by their
  coupling maps and basis gates, never by name, because device-like backends
  often share a name.
"""

from __future__ import annotations

from ..core.checks import CheckContext, CheckResult, Detail, make_finding
from ..core.model import Execution, ExecItem, Finding, FindingTarget, Layout, Target, Transpile
from . import convert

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
    """R7: an observable passed unmapped to a transpiled circuit whose qubits moved."""
    result = CheckResult()
    for execution in context.run.executions:
        if execution.kind != "estimator":
            continue
        for item in execution.items:
            transpile = context.index.transpile_by_output.get(item.program or "")
            if transpile is None or item.observables_layout_applied is None:
                continue
            result.examined += 1
            program = context.index.programs.get(transpile.output or "")
            width = program.num_qubits if program else 0
            if item.observables_layout_applied or not _moved(transpile.layout, width):
                continue
            layout = transpile.layout
            placed = layout.initial if layout else []
            message = (
                "the observable was passed without apply_layout, but transpiling placed virtual "
                f"qubits on physical qubits {placed}; the estimator measured the wrong qubits"
            )
            detail = Detail(
                related=[loc for loc in (transpile.at,) if loc],
                next_step="Pass observable.apply_layout(isa_circuit.layout).",
                target=FindingTarget(program=item.program or "", stage="transpiled"),
                evidence={"initial_layout": [str(i) for i in layout.initial] if layout else []},
            )
            result.findings.append(make_finding("R7", "problem", message, execution.at, detail))
    return result


def _pairs(item: ExecItem) -> tuple[set[frozenset[int]], set[str]] | None:
    if item.circuit_b64 is None:
        return None
    try:
        circuit = convert.circuit_from_b64(item.circuit_b64)
    except Exception:  # bytes from another Qiskit version may not load
        return None
    pairs: set[frozenset[int]] = set()
    names: set[str] = set()
    for instruction in circuit.data:
        name = instruction.operation.name
        if name in NOT_GATES:
            continue
        names.add(name)
        if len(instruction.qubits) == 2:
            pairs.add(frozenset(circuit.find_bit(q).index for q in instruction.qubits))
    return pairs, names


def _undirected(target: Target) -> set[frozenset[int]] | None:
    return None if target.coupling is None else {frozenset(edge) for edge in target.coupling}


def target_mismatch(context: CheckContext) -> CheckResult:
    """R9: what was transpiled for and what it ran on disagree."""
    result = CheckResult()
    for execution in context.run.executions:
        backend_target = execution.backend.target
        for item in execution.items:
            transpile = context.index.transpile_by_output.get(item.program or "")
            if transpile is None or transpile.target is None or backend_target is None:
                continue
            result.examined += 1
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


def _mismatch(
    execution: Execution, item: ExecItem, transpile: Transpile, backend: Target
) -> Finding | None:
    detail = Detail(
        related=[loc for loc in (transpile.at,) if loc],
        next_step="Transpile for the backend you run on: transpile(circuit, backend).",
        target=FindingTarget(program=item.program or "", stage="executed"),
    )
    missing_pairs, missing_gates = _unsupported(item, backend)
    if missing_pairs or missing_gates:
        parts = []
        if missing_pairs:
            parts.append(f"qubit pairs {missing_pairs} it does not couple")
        if missing_gates:
            parts.append(f"gates {missing_gates} it does not support")
        backend_name = execution.backend.cls.rsplit(".", 1)[-1]
        message = (
            f"the circuit was transpiled for a different target than {backend_name}, "
            f"and uses {' and '.join(parts)}"
        )
        detail.evidence = {
            "missing_pairs": [str(p) for p in missing_pairs],
            "missing_gates": missing_gates,
        }
        return make_finding("R9", "problem", message, execution.at, detail)
    source = transpile.target
    if source is None:
        return None
    basis_differs = bool(source.basis and backend.basis and set(source.basis) != set(backend.basis))
    if _undirected(source) != _undirected(backend) or basis_differs:
        message = (
            "the circuit was transpiled for a target whose coupling map or basis differs "
            "from the backend it ran on"
        )
        return make_finding("R9", "warning", message, execution.at, detail)
    return None


CHECKS = [("R7", unmapped_observable), ("R9", target_mismatch)]
