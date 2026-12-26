"""Structure rules (S1-S6, group "Circuit structure"): shapes that are almost always mistakes.

S7 is in the Qiskit adapter, since it needs Qiskit's layout semantics.

Each rule reads only the recorded ops, lineage and executions, and needs facts
a static linter can't see reliably: qubit and clbit indices after loops and
broadcasting, which circuit actually ran, and the parameter objects behind a
binding.

* **S1** a circuit returned by ``compose``/``copy``/``assign_parameters``/
  ``inverse``/``power``, or by ``from_qasm_str``/``from_qasm_file``/
  ``from_instructions`` called on a circuit, is never used (problem)
* **S2** ``measure_all()`` on a circuit that already had classical bits (warning)
* **S3** a gate after a qubit's final measurement (warning)
* **S4** a classical bit written twice with no read in between (warning)
* **S5** a measured qubit no gate touched, while the qubits measured with it
  were all touched by one line, as a loop one short would leave it (warning)
* **S6** parameter values given as a list, where creation order differs
  from the alphabetical order Qiskit binds in (warning): to
  ``assign_parameters``, or in a Sampler or Estimator PUB
  (``sampler.run([(qc, [1.0, 0.5])])``), which binds the same way. Given to
  an operator (``SparsePauliOp.assign_parameters``) whose parameters the SDK
  keeps in no fixed order, a list is a problem
* **S12** an instruction added to a transpiled circuit by your circuit's
  qubit number, after transpiling moved that qubit (problem when the qubit
  it lands on holds none of your circuit's qubits, warning when it holds
  another one)

S2-S5 read each measured circuit that was run or transpiled.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

from ..model import ExecItem, Finding, FindingTarget, Layout, Op, SourceLoc
from .base import CheckContext, CheckResult, Detail, RunIndex, make_finding

NOT_GATES = frozenset({"measure", "barrier", "delay"})
# Simulator instructions that read the state rather than change it. Aer
# names them ``save_*``; other SDKs' adapters record such instructions
# under the same prefix.
SAVES = "save_"
DERIVING = {
    "compose": (
        "`compose()` returned a new circuit that is never used; "
        "the circuit it was called on is unchanged"
    ),
    "copy": "`copy()` returned a circuit that is never used",
    "assign_parameters": "`assign_parameters()` returned a bound circuit that is never used",
    "inverse": "`inverse()` returned a circuit that is never used",
    "power": "`power()` returned a circuit that is never used",
    "remove_final_measurements": (
        "`remove_final_measurements(inplace=False)` returned a circuit that is never used; "
        "the circuit it was called on still measures"
    ),
}
STATIC = ("from_qasm_str", "from_qasm_file", "from_instructions")
DERIVING |= {
    via: (
        f"`{via}()` builds and returns a new circuit, which is never used; "
        "calling it on a circuit leaves that circuit unchanged"
    )
    for via in STATIC
}
NEXT_STEPS = {
    "compose": "Pass `inplace=True`, or assign the result and run that circuit.",
} | {via: f"Assign the result: `qc = QuantumCircuit.{via}(...)`." for via in STATIC}
MEASURE_ALL_REGISTER = "meas"


def _measured_at(ops: list[Op]) -> SourceLoc | None:
    """Return where a circuit was first measured, the line the Coverage tab points to."""
    return next((op.at for op in ops if op.name == "measure" and op.at is not None), None)


def _measured_programs(
    index: RunIndex, transpiled: bool = True
) -> Iterable[tuple[str, list[Op]]]:
    """Yield each measured circuit sent to run or transpiled, as it was built, once per version.

    A run whose results never came back (the script raised in ``result()``)
    still counts: these checks read the circuit, not its outcomes. So does
    a circuit that was only transpiled, which is how a script that never
    runs anything (one that drew a circuit and its transpiled form) states
    which circuit it means to run. A circuit only built, or only composed
    into another, is left out: ops after a measurement there may be meant.
    ``transpiled=False`` yields only what was sent to run.
    """
    seen: set[tuple[str, int]] = set()
    candidates: list[tuple[str, list[Op]]] = []
    for _, _, item in index.submitted_items():
        logical = index.logical_ops(item)
        if logical is not None:
            candidates.append(logical)
    if transpiled:
        for transpile in index.run.transpiles:
            ops = index.resolved_ops(transpile.input)
            candidates.append(
                (transpile.input, [op for op in ops if op.index < transpile.input_version])
            )
    for program_id, ops in candidates:
        key = (program_id, len(ops))
        if not any(op.name == "measure" for op in ops):
            continue
        if key not in seen:
            seen.add(key)
            yield program_id, ops


def unused_result(context: CheckContext) -> CheckResult:
    """S1: a derived circuit that is never run, transpiled, composed, derived from or extended.

    Handing it to ``Statevector``, ``Operator`` and the like (a recorded
    use) counts as using it. When the script raised, a result it had no
    chance to use yet is not reported: only one whose parent circuit the
    program went on to extend, so it kept working with the original.
    """
    run = context.run
    last_op: dict[str, int] = {}
    for op in run.ops:
        if op.origin != "derived":
            last_op[op.program] = max(last_op.get(op.program, -1), op.index)
    used = {item.program for e in run.executions for item in e.items}
    used |= {use.program for use in run.uses}
    used |= {t.input for t in run.transpiles}
    used |= {edge.parent for edge in run.lineage if edge.parent != edge.child}
    used |= {edge.other for edge in run.lineage if edge.other}
    used |= {op.program for op in run.ops if op.origin != "derived"}
    result = CheckResult()
    for edge in run.lineage:
        if edge.via not in DERIVING:
            continue
        result.saw(edge.at)
        if edge.child in used or edge.child == edge.parent:
            continue
        if run.manifest.raised and last_op.get(edge.parent, -1) < edge.parent_version:
            continue
        detail = Detail(
            next_step=NEXT_STEPS.get(edge.via, "Use the returned circuit, or remove the call."),
            target=FindingTarget(program=edge.parent, stage="built"),
            evidence={"via": edge.via},
        )
        result.findings.append(make_finding("S1", "problem", DERIVING[edge.via], edge.at, detail))
    return result


def measure_all_over_existing(context: CheckContext) -> CheckResult:
    """S2: measure_all() added a second classical register to a circuit that already had one."""
    result = CheckResult()
    for program_id, ops in _measured_programs(context.index):
        program = context.index.programs.get(program_id)
        if program is None:
            continue
        result.saw(_measured_at(ops))
        meas = next((r for r in program.cregs if r.name == MEASURE_ALL_REGISTER), None)
        others = [r for r in program.cregs if r.name != MEASURE_ALL_REGISTER and r.bits]
        if meas is None or not others:
            continue
        writes = [
            op for op in ops if op.name == "measure" and op.clbits and op.clbits[0] in meas.bits
        ]
        lines = {(op.at.file, op.at.line) for op in writes if op.at}
        if len(lines) != 1:
            continue
        at = writes[0].at
        register_names = ", ".join(r.name for r in others)
        message = (
            "`measure_all()` added register `meas` to a circuit that already has "
            f"{register_names}; "
            "counts keys now hold both registers, separated by a space"
        )
        detail = Detail(
            next_step="Use `measure()` into the existing register, or create the circuit without "
            "classical bits.",
            target=FindingTarget(
                program=program_id, op_start=writes[0].index, op_end=writes[-1].index
            ),
            evidence={"existing_registers": [r.name for r in others]},
        )
        result.findings.append(make_finding("S2", "warning", message, at, detail))
    return result


def gate_after_final_measure(context: CheckContext) -> CheckResult:
    """S3: a gate on a qubit after that qubit's last measurement cannot affect the counts.

    A gate that also acts on a qubit measured later can (a `cx` whose
    control was measured still flips its target), so it is not reported.
    Neither is a ``reset`` (returning a qubit to ``|0⟩`` once it has been
    read is tidying up) or an instruction that saves the state.
    """
    result = CheckResult()
    for program_id, ops in _measured_programs(context.index):
        result.saw(_measured_at(ops))
        last_measure: dict[int, int] = {}
        for position, op in enumerate(ops):
            if op.name == "measure":
                for qubit in op.qubits:
                    last_measure[qubit] = position
        for position, op in enumerate(ops):
            if op.name in NOT_GATES or op.name == "reset" or op.name.startswith(SAVES):
                continue
            late = [q for q in op.qubits if q in last_measure and position > last_measure[q]]
            if late and all(last_measure.get(q, -1) < position for q in op.qubits):
                message = (
                    f"`{op.name}` on qubit {late[0]} comes after its final measurement, "
                    "so it cannot change any result when this circuit runs"
                )
                detail = Detail(
                    next_step="Move the gate before the measurement, or remove it.",
                    target=FindingTarget(program=program_id, op_start=op.index, op_end=op.index),
                    evidence={"qubit": late[0]},
                )
                result.findings.append(make_finding("S3", "warning", message, op.at, detail))
                break
    return result


def _run_ends(index: RunIndex) -> dict[str, set[int]]:
    """Return, for each measured circuit, the op index each of its runs stopped at."""
    ends: dict[str, set[int]] = {}
    for program_id, ops in _measured_programs(index, transpiled=False):
        ends.setdefault(program_id, set()).add(ops[-1].index + 1)
    return ends


def _overwrite(program_id: str, op: Op, first: Op, clbit: int, after_run: bool) -> Finding:
    """Return the S4 finding for ``op`` measuring into ``clbit``, which ``first`` wrote."""
    if after_run:
        message = (
            f"classical bit {clbit} is measured into again after the circuit ran: the circuit "
            f"still holds the earlier measurement of qubit {first.qubits[0]} and every gate "
            "before it, and runs them again"
        )
        step = "Build a new circuit for each run, or measure into a different classical bit."
    else:
        message = (
            f"classical bit {clbit} is overwritten: it already held "
            f"the measurement of qubit {first.qubits[0]}, which is lost"
        )
        step = "Measure into a different classical bit."
    detail = Detail(
        related=[first.at] if first.at else [],
        next_step=step,
        target=FindingTarget(program=program_id, op_start=op.index, op_end=op.index),
        evidence={"clbit": clbit, "after_run": after_run},
    )
    return make_finding("S4", "warning", message, op.at, detail)


def clbit_overwritten(context: CheckContext) -> CheckResult:
    """S4: a classical bit written by a second measurement before anything read the first.

    A run of the circuit between the two reads the first, but the circuit
    still holds it: one circuit reused across the turns of a loop runs
    every earlier turn's gates again. That is reported with its own message.
    """
    result = CheckResult()
    ends = _run_ends(context.index)
    for program_id, ops in _measured_programs(context.index):
        result.saw(_measured_at(ops))
        pending: dict[int, Op] = {}
        ran: set[int] = set()
        program_ends = ends.get(program_id, set())
        for op in ops:
            if op.index in program_ends:
                ran.update(pending)
            if op.name != "measure":
                for clbit in op.clbits:
                    pending.pop(clbit, None)
                continue
            for clbit in op.clbits:
                if clbit in pending:
                    result.findings.append(
                        _overwrite(program_id, op, pending[clbit], clbit, clbit in ran)
                    )
                pending[clbit] = op
                ran.discard(clbit)
    return result


def _gate_lines_and_measures(
    ops: list[Op],
) -> tuple[dict[int, set[tuple[str, int]]], dict[tuple[str, int], list[Op]]]:
    """Return the source lines that set each qubit, and the measure ops grouped by line."""
    touched: dict[int, set[tuple[str, int]]] = {}
    groups: dict[tuple[str, int], list[Op]] = {}
    for op in ops:
        if op.at is None:
            continue
        if op.name == "measure":
            groups.setdefault((op.at.file, op.at.line), []).append(op)
        elif op.name not in NOT_GATES and op.name != "reset":
            for qubit in op.qubits:
                touched.setdefault(qubit, set()).add((op.at.file, op.at.line))
    return touched, groups


def _separate_ops(ops: list[Op], line: tuple[str, int], qubits: list[int]) -> int:
    """Return how many ops from ``line`` act on any of ``qubits``.

    A loop or a broadcast (``h([0, 1])``) leaves one op per qubit; a single
    two-qubit gate such as ``cx(0, 1)`` touches both qubits with one op and
    is not a layer a loop could have cut short.
    """
    wanted = set(qubits)
    return sum(
        1
        for op in ops
        if op.at is not None
        and (op.at.file, op.at.line) == line
        and op.name not in NOT_GATES
        and wanted.intersection(op.qubits)
    )


def _writes_bits(ops: list[Op], line: tuple[str, int]) -> bool:
    """Return whether every gate from ``line`` is an ``x``: it writes a bit string."""
    return all(
        op.name == "x"
        for op in ops
        if op.at is not None and (op.at.file, op.at.line) == line and op.name not in NOT_GATES
    )


def _one_short(present: list[int], missing: list[int]) -> bool:
    """Return whether ``missing`` is the one qubit a loop over ``present`` stopped short of.

    The set qubits are a run with no gaps and the missing one sits just
    past either end. A qubit missing from the middle, or several missing,
    is what a loop with a condition inside it leaves (``if bit: qc.h(i)``),
    and is meant.
    """
    low, high = min(present), max(present)
    return (
        len(missing) == 1
        and high - low + 1 == len(set(present))
        and missing[0] in (low - 1, high + 1)
    )


def untouched_measured_qubit(context: CheckContext) -> CheckResult:
    """S5: a measured qubit left out of a gate layer every other measured qubit got.

    The layer is one line that put a separate gate on each of the other
    measured qubits, as a loop or a broadcast does, and the qubit left out
    is the one just past the end of that run (:func:`_one_short`). A line
    of ``x`` gates alone is not such a layer: ``qc.x([0, 1])`` before
    measuring three qubits writes the bit string ``011``, and the 0 is meant.
    """
    result = CheckResult()
    for program_id, ops in _measured_programs(context.index):
        result.saw(_measured_at(ops))
        touched, groups = _gate_lines_and_measures(ops)
        for group in groups.values():
            qubits = [op.qubits[0] for op in group if op.qubits]
            missing = [q for q in qubits if q not in touched]
            present = [q for q in qubits if q in touched]
            shared = {
                line
                for line in (
                    set.intersection(*(touched[q] for q in present)) if len(present) >= 2 else set()
                )
                if _separate_ops(ops, line, present) >= 2 and not _writes_bits(ops, line)
            }
            if not missing or not shared or not _one_short(present, missing):
                continue
            file, line = sorted(shared)[0]
            message = (
                f"qubit {missing[0]} is measured but no gate acts on it, while qubits {present} "
                f"were all set by {file}:{line}; it will always read 0"
            )
            detail = Detail(
                related=[SourceLoc(file=file, line=line, function="")],
                next_step=f"Check the range or loop at {file}:{line}.",
                target=FindingTarget(
                    program=program_id, op_start=group[0].index, op_end=group[-1].index
                ),
                evidence={"qubit": missing[0]},
            )
            result.findings.append(make_finding("S5", "warning", message, group[0].at, detail))
    return result


def _out_of_order(context: CheckContext, program: str, order: list[str]) -> list[str] | None:
    """Return the order ``program``'s parameters were created in, if it differs from ``order``."""
    created = _creation_order(context.index.resolved_ops(program), order)
    return created if len(order) > 1 and created != order else None


def _positional_finding(
    given: str, order: list[str], created: list[str], program: str, at: SourceLoc | None
) -> Finding:
    """Return S6 for values ``given`` as a list, bound in ``order``, not ``created``."""
    message = (
        f"{given} as a list, which Qiskit binds in sorted order {order}; "
        f"the parameters were created in the order {created}"
    )
    detail = Detail(
        next_step="Pass a dict `{parameter: value}`, so each value lands on its parameter.",
        target=FindingTarget(program=program, stage="built"),
        evidence={"binding_order": order, "creation_order": created},
    )
    return make_finding("S6", "warning", message, at, detail)


def _positional_pubs(context: CheckContext, result: CheckResult) -> None:
    """Add S6 for each run line that gave a PUB's parameter values as a list out of order."""
    reported: set[tuple[str, int, str]] = set()
    for execution, _, item in context.index.submitted_items():
        program = context.built_program(item)
        order = item.parameter_order
        if not item.positional_binding or not order or program is None or execution.at is None:
            continue
        result.saw(execution.at)
        where = (execution.at.file, execution.at.line, program.id)
        created = _out_of_order(context, program.id, order)
        if created is None or where in reported:
            continue
        reported.add(where)
        primitive = "Estimator" if execution.kind == "estimator" else "Sampler"
        result.findings.append(
            _positional_finding(
                f"this {primitive} PUB gives its parameter values",
                order,
                created,
                program.id,
                execution.at,
            )
        )


def _operator_bindings(context: CheckContext, result: CheckResult) -> None:
    """Add S6 for values given to an operator as a list its parameters have no fixed order for."""
    for note in context.run.operator_bindings:
        result.saw(note.at)
        if note.fixed_order:
            continue
        message = (
            "`assign_parameters` on an operator got its values as a list, but this Qiskit "
            "keeps an operator's parameters in no fixed order, so which value goes to which "
            f"parameter changes from run to run; this run used {note.order}"
        )
        detail = Detail(
            next_step="Pass a dict `{parameter: value}`, so each value lands on its parameter.",
            evidence={"binding_order": note.order},
        )
        result.findings.append(make_finding("S6", "problem", message, note.at, detail))


def positional_binding(context: CheckContext) -> CheckResult:
    """S6: values bound by position in an order that differs from the parameters' creation."""
    result = CheckResult()
    for edge in context.run.lineage:
        if (
            edge.via != "assign_parameters"
            or not edge.positional_binding
            or not edge.parameter_order
        ):
            continue
        result.saw(edge.at)
        created = _out_of_order(context, edge.parent, edge.parameter_order)
        if created is not None:
            result.findings.append(
                _positional_finding(
                    "`assign_parameters` got its values",
                    edge.parameter_order,
                    created,
                    edge.parent,
                    edge.at,
                )
            )
    _positional_pubs(context, result)
    _operator_bindings(context, result)
    return result


def _creation_order(ops: list[Op], names: list[str]) -> list[str]:
    patterns = {name: re.compile(rf"(?<![\w\[]){re.escape(name)}(?![\w])") for name in names}
    seen: list[str] = []
    for op in ops:
        for param in op.params:
            if isinstance(param, str):
                for name, pattern in patterns.items():
                    if name not in seen and pattern.search(param):
                        seen.append(name)
    return seen + [name for name in names if name not in seen]


IGNORED_AFTER_TRANSPILE = frozenset({"barrier", "delay"})


def _whole_circuit_calls(ops: list[Op], width: int) -> set[int]:
    """Return the calls that act on every qubit (``measure_all()``), which pick no qubit."""
    qubits: dict[int, set[int]] = {}
    for op in ops:
        qubits.setdefault(op.call, set()).update(op.qubits)
    return {call for call, touched in qubits.items() if len(touched) >= width}


def _added_ops(context: CheckContext, item: ExecItem, width: int) -> list[Op]:
    """Return the instructions the program added to a transpiled circuit before it ran."""
    recorded = context.index.ops.get(item.program or "", [])
    limit = item.version if item.version is not None else len(recorded)
    ops = [
        op
        for op in recorded
        if op.origin != "derived" and op.index < limit and op.name not in IGNORED_AFTER_TRANSPILE
    ]
    whole = _whole_circuit_calls(ops, width)
    return [op for op in ops if op.call not in whole]


def _moved_qubit(op: Op, layout: Layout) -> tuple[int, int, int | None] | None:
    """Return the first qubit ``op`` names by your circuit's number after it moved.

    That is the qubit, where your circuit's qubit of that number ended up,
    and which of your circuit's qubits the named qubit holds (None if none).
    """
    where = layout.final or layout.initial
    for qubit in op.qubits:
        if qubit < layout.input_qubits and where[qubit] != qubit:
            holder = where.index(qubit) if qubit in where else None
            return qubit, where[qubit], holder
    return None


def _moved_finding(program: str, op: Op, moved: tuple[int, int, int | None]) -> Finding:
    """Return S12 for ``op``, which names a qubit by a number transpiling moved."""
    qubit, placed, holder = moved
    held = (
        "holds none of your circuit's qubits, so it acts on an idle qubit"
        if holder is None
        else f"now holds your circuit's qubit {holder}"
    )
    message = (
        f"`{op.name}` on qubit {qubit} of the transpiled circuit: transpiling moved your "
        f"circuit's qubit {qubit} to qubit {placed}, and qubit {qubit} {held}"
    )
    detail = Detail(
        next_step="Add the instruction before transpiling, or use the qubit the layout gives: "
        f"`layout.final_index_layout()[{qubit}]` is {placed}.",
        target=FindingTarget(program=program, op_start=op.index, op_end=op.index),
        evidence={"qubit": qubit, "placed": placed, "holder": holder},
    )
    return make_finding("S12", "problem" if holder is None else "warning", message, op.at, detail)


def transpiled_qubit_moved(context: CheckContext) -> CheckResult:
    """S12: an instruction added to a transpiled circuit by a qubit number transpiling moved."""
    result = CheckResult()
    reported: set[tuple[str, int]] = set()
    for _, _, item in context.index.submitted_items():
        transpile = context.index.transpile_of(item.program)
        program = context.index.programs.get(item.program or "")
        if transpile is None or transpile.layout is None or program is None:
            continue
        for op in _added_ops(context, item, program.num_qubits):
            result.saw(op.at)
            moved = _moved_qubit(op, transpile.layout)
            where = (item.program or "", op.call)
            if moved is None or where in reported:
                continue
            reported.add(where)
            result.findings.append(_moved_finding(item.program or "", op, moved))
    return result


CHECKS = [
    ("S1", unused_result),
    ("S2", measure_all_over_existing),
    ("S3", gate_after_final_measure),
    ("S4", clbit_overwritten),
    ("S5", untouched_measured_qubit),
    ("S6", positional_binding),
    ("S12", transpiled_qubit_moved),
]
