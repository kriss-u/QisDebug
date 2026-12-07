"""Pipeline checks (group "What ran", P1, P3, P4, P6-P9): what ran differs from what was built.

* **P1** gates were added to a circuit after it was transpiled, and the
  transpiled copy, without them, is what ran (problem)
* **P3** an ideal backend returned an outcome the circuit you built cannot
  produce (problem). For a transpiled circuit the reference is the circuit as
  it was when transpiled, so a transpiler or layout fault shows here.
* **P4** the counts are far less likely than shot noise allows under the
  exact distribution (G-test, alpha 1e-3, Holm-corrected; warning)
* **P6** gates were added to a circuit after its last run, and nothing used
  the circuit afterwards, so they never ran (warning)
* **P7** a circuit sampled for counts has classical bits no measurement
  writes, so they read 0 in every shot: no measurement at all (problem), or
  a whole register left unwritten while others are measured (warning)
* **P8** an Estimator ran a circuit whose measurements change what it
  estimates: an observable with X or Y on a measured qubit, or a gate on a
  qubit after its measurement (problem)
* **P9** a noise model adds errors to gates that never ran, so the gates
  that did ran without noise: none of them (problem), or every gate of
  one size, such as ``ecr`` while the two-qubit noise is on ``cx``
  (warning). One noiseless gate among noisy ones of its size (``rz``, which
  ``NoiseModel.from_backend`` leaves ideal) is not reported.

P3 and P4 skip noisy and non-ideal backends: their outputs always differ
from ideal, so any threshold would be a hidden expectation.
"""

from __future__ import annotations

from collections.abc import Iterator

from .. import stats
from ..adapter import Instruction, Skip
from ..model import ExecItem, Execution, Finding, FindingTarget, Op, Program, SourceLoc
from .base import NOISY_REASON, CheckContext, CheckResult, Detail, flat, make_finding
from .structure import MEASURE_ALL_REGISTER

ALPHA = 1e-3
MAX_LISTED = 4
NOT_INSTRUCTIONS = frozenset({"barrier", "delay"})
CONTROL_FLOW = frozenset({"if_else", "while_loop", "for_loop", "switch_case", "box"})


def stale_transpile(context: CheckContext) -> CheckResult:
    """P1: the executed transpiled circuit is missing gates added to its source afterwards."""
    result = CheckResult()
    index = context.index
    for execution in context.run.executions:
        for item in execution.items:
            transpile = index.transpile_of(item.program)
            if transpile is None or item.source_version is None:
                continue
            result.saw(execution.at)
            later = [
                op
                for op in index.resolved_ops(transpile.input)
                if transpile.input_version <= op.index < item.source_version
            ]
            if not later:
                continue
            home = execution.at
            transpiled = f" at {_where(transpile.at, home)}" if transpile.at else ""
            message = (
                f"this run executed a copy transpiled{transpiled}, before {len(later)} more "
                f"gate(s) were added to its source ({_gates_by_line(later, home)}); "
                "those gates did not run"
            )
            detail = Detail(
                related=[
                    loc for loc in (transpile.at, *(op.at for op in later[:MAX_LISTED])) if loc
                ],
                next_step="Transpile after the circuit is complete, or again before running.",
                target=FindingTarget(
                    program=transpile.input, op_start=later[0].index, op_end=later[-1].index
                ),
                evidence={
                    "transpiled_ops": transpile.input_version,
                    "source_ops": item.source_version,
                },
            )
            result.findings.append(make_finding("P1", "problem", message, execution.at, detail))
    return result


def _where(loc: SourceLoc, home: SourceLoc | None) -> str:
    """Return ``line N`` within ``home``'s file, or ``file:N`` for another file."""
    if home is not None and loc.file == home.file:
        return f"line {loc.line}"
    return f"{loc.file}:{loc.line}"


def _gates_by_line(ops: list[Op], home: SourceLoc | None) -> str:
    """Name the gates grouped by the line that added them, as "`cx` at line 19"."""
    groups: dict[str, list[str]] = {}
    for op in ops:
        where = f" at {_where(op.at, home)}" if op.at else ""
        names = groups.setdefault(where, [])
        if f"`{op.name}`" not in names:
            names.append(f"`{op.name}`")
    shown = [", ".join(names) + where for where, names in list(groups.items())[:MAX_LISTED]]
    more = len(groups) - MAX_LISTED
    return "; ".join(shown) + (f"; and {more} more line(s)" if more > 0 else "")


def _impossible(
    execution: Execution, item: ExecItem, counts: dict[str, int], impossible: list[str]
) -> Finding:
    shown = ", ".join(f"'{k}' ({counts[k]} shots)" for k in impossible[:MAX_LISTED])
    detail = Detail(
        next_step="Compare the transpiled circuit with the one you built (layout and routing).",
        target=FindingTarget(program=item.program or "", stage="executed"),
        evidence={"impossible": impossible, "shots": sum(counts.values())},
    )
    message = f"the backend returned outcomes the built circuit cannot produce: {shown}"
    return make_finding("P3", "problem", message, execution.at, detail)


def _unlikely(execution: Execution, item: ExecItem, statistic: float, p_value: float) -> Finding:
    detail = Detail(
        next_step="Check that the circuit that ran is the one you built, and the shot count.",
        target=FindingTarget(program=item.program or "", stage="executed"),
        evidence={"g": statistic, "p_value": p_value, "alpha": ALPHA},
    )
    message = (
        "sampled counts are very unlikely under the exact distribution "
        f"(G = {statistic:.1f}, p = {p_value:.1e})"
    )
    return make_finding("P4", "warning", message, execution.at, detail)


def sampled_counts(context: CheckContext) -> CheckResult:
    """P3 and P4 together: impossible outcomes, then a G-test for the rest."""
    result = CheckResult()
    tested: list[tuple[Execution, ExecItem, float, float]] = []
    for execution, _, item in context.index.measured_items():
        if not execution.backend.ideal:
            result.skipped.append(NOISY_REASON)
            continue
        exact = context.exact_distribution(context.built_bytes(item), item.parameter_values)
        if isinstance(exact, str):
            result.skipped.append(exact)
            continue
        result.saw(execution.at)
        counts = {k: int(v) for k, v in flat(item.counts or {}).items()}
        impossible = stats.impossible_outcomes(counts, flat(exact))
        if impossible:
            result.findings.append(_impossible(execution, item, counts, impossible))
            continue
        statistic, dof, p_value = stats.g_test(counts, flat(exact))
        if dof:
            tested.append((execution, item, statistic, p_value))
    significant = stats.holm([entry[3] for entry in tested], ALPHA)
    result.findings.extend(_unlikely(*entry) for entry, flag in zip(tested, significant) if flag)
    return result


def _last_runs(context: CheckContext) -> dict[str, tuple[int, SourceLoc | None]]:
    """Return, for each circuit that ran, the version that ran last and where.

    A transpiled copy's run counts as a run of its source at the version
    the source had when the copy was submitted, so gates added between the
    transpile and the run are P1's, not P6's.
    """
    index = context.index
    runs: dict[str, tuple[int, SourceLoc | None]] = {}
    for execution, _, item in index.submitted_items():
        transpile = index.transpile_of(item.program)
        program, version = (
            (transpile.input, item.source_version)
            if transpile is not None
            else (item.program, item.version)
        )
        if program is None or version is None:
            continue
        if version >= runs.get(program, (-1, None))[0]:
            runs[program] = (version, execution.at)
    return runs


def _last_consumed(context: CheckContext, program: str, ran: int) -> int | None:
    """Return the latest version of ``program`` anything consumed, or None if unknown.

    Running, transpiling, handing it on (``Statevector``, ``compose``) and
    deriving a circuit from it all consume it. ``compose`` into another
    circuit records no version of the circuit composed in, so that leaves it
    unknown.
    """
    run = context.run
    versions = [ran]
    versions += [t.input_version for t in run.transpiles if t.input == program]
    versions += [u.version for u in run.uses if u.program == program]
    versions += [e.parent_version for e in run.lineage if e.parent == program]
    if any(e.other == program for e in run.lineage):
        return None
    return max(versions)


def added_after_run(context: CheckContext) -> CheckResult:
    """P6: gates added to a circuit after it last ran, which nothing used afterwards."""
    result = CheckResult()
    for program, (ran, run_at) in _last_runs(context).items():
        result.saw(run_at)
        consumed = _last_consumed(context, program, ran)
        if consumed is None:
            continue
        later: list[Op] = [
            op
            for op in context.index.resolved_ops(program)
            if op.index >= consumed and op.name not in NOT_INSTRUCTIONS
        ]
        if not later:
            continue
        names = ", ".join(f"`{op.name}`" for op in later[:MAX_LISTED])
        message = (
            f"{len(later)} instruction(s) ({names}) were added to this circuit after it ran, "
            "and it was not run again, so the results come from the circuit without them"
        )
        detail = Detail(
            related=[loc for loc in (run_at,) if loc],
            next_step="Add them before running the circuit, or run it again after adding them.",
            target=FindingTarget(program=program, op_start=later[0].index, op_end=later[-1].index),
            evidence={"ran_ops": ran, "ops": later[-1].index + 1},
        )
        result.findings.append(make_finding("P6", "warning", message, later[0].at, detail))
    return result


def _sampled(
    context: CheckContext,
) -> Iterator[tuple[Execution, Program, list[Instruction] | Skip]]:
    """Yield each distinct circuit run for counts that has classical bits, with what it held.

    Estimator runs need no measurement, and neither does a run whose state
    the program read (``get_statevector()``) or saved (``save_statevector``):
    those circuits are simulated for a state, not sampled.
    """
    state_reads = {(read.execution, read.item) for read in context.run.state_reads}
    seen: set[str] = set()
    for execution, number, item in context.index.submitted_items():
        program = context.index.programs.get(item.program or "")
        data = item.circuit_b64
        if (
            execution.kind == "estimator"
            or (execution.id, number) in state_reads
            or program is None
            or not program.num_clbits
            or data is None
            or data in seen
        ):
            continue
        seen.add(data)
        instructions = context.adapter.instructions(data)
        if isinstance(instructions, Skip) or not any(
            i.name.startswith("save_") for i in instructions
        ):
            yield execution, program, instructions


def _never_measured(execution: Execution, program: Program, bits: int) -> Finding:
    """Return P7's problem: a sampled circuit with classical bits and no measurement."""
    message = (
        f"this circuit has {bits} classical bit(s) and no measurement, so every shot reads "
        f"`{'0' * bits}` whatever its gates do"
    )
    detail = Detail(
        next_step="Measure the qubits into the classical bits before running it "
        "(`qc.measure(qubits, clbits)`), or create it without classical bits and use "
        "`measure_all()`.",
        related=[loc for loc in (program.created_at,) if loc],
        target=FindingTarget(program=program.id),
        evidence={"clbits": bits},
    )
    return make_finding("P7", "problem", message, execution.at, detail)


def _register_never_written(
    execution: Execution, program: Program, register: str, measured: list[str]
) -> Finding:
    """Return P7's warning: one whole classical register no measurement writes."""
    message = (
        f"classical register `{register}` is never measured into, so it reads all zeros in "
        f"every shot; this circuit's measurements go to {', '.join(f'`{m}`' for m in measured)}"
    )
    detail = Detail(
        next_step=f"Measure into `{register}`, or read the register the measurements go to.",
        related=[loc for loc in (program.created_at,) if loc],
        target=FindingTarget(program=program.id),
        evidence={"register": register, "measured_registers": measured},
    )
    return make_finding("P7", "warning", message, execution.at, detail)


def unmeasured_bits(context: CheckContext) -> CheckResult:
    """P7: a circuit sampled for counts has classical bits no measurement writes.

    Any instruction that names a classical bit counts as writing it, so a
    measurement inside a control-flow block or a custom instruction is never
    missed; that errs toward silence. Bits left over in a register that is
    otherwise measured are not reported: ``QuantumCircuit(3, 3)`` measuring
    two qubits is common and harmless. A register left over by
    ``measure_all()`` or ``measure_active()`` is S2's.
    """
    result = CheckResult()
    for execution, program, instructions in _sampled(context):
        if isinstance(instructions, Skip):
            result.skipped.append(instructions.reason)
            continue
        result.saw(execution.at)
        written = {bit for instruction in instructions for bit in instruction.clbits}
        if not written:
            result.findings.append(_never_measured(execution, program, program.num_clbits))
            continue
        measured = [r.name for r in program.cregs if written & set(r.bits)]
        if MEASURE_ALL_REGISTER in measured:
            continue
        result.findings.extend(
            _register_never_written(execution, program, register.name, measured)
            for register in program.cregs
            if register.bits and not written & set(register.bits)
        )
    return result


def _measured_qubits(instructions: list[Instruction]) -> tuple[set[int], set[int]]:
    """Return the qubits a circuit measures, and those a gate acts on after their measurement."""
    measured: set[int] = set()
    touched_after: set[int] = set()
    for instruction in instructions:
        if instruction.name == "measure":
            measured.update(instruction.qubits)
        elif instruction.name not in NOT_INSTRUCTIONS:
            touched_after.update(set(instruction.qubits) & measured)
    return measured, touched_after


def _collapsed_terms(observables: list[dict[str, float]], measured: set[int]) -> list[str]:
    """Return the Pauli terms with X or Y on a measured qubit; labels put qubit 0 last."""
    return sorted(
        {
            label
            for observable in observables
            for label in observable
            if any(
                q < len(label) and label[len(label) - 1 - q] in "XY" for q in measured
            )
        }
    )


def measured_estimator_circuit(context: CheckContext) -> CheckResult:
    """P8: an Estimator ran a circuit whose measurements change what it estimates.

    ``StatevectorEstimator`` refuses a circuit with measurements, but Aer's
    Estimator keeps them: a measurement collapses its qubit, so an observable
    with X or Y on it, or a gate on it afterwards, no longer gives the value
    of the circuit without measurements. Z and I on a qubit measured last
    are unaffected and not reported.
    """
    result = CheckResult()
    for execution, _, item in context.index.submitted_items():
        failed = execution.success is False
        if execution.kind != "estimator" or failed or item.circuit_b64 is None:
            continue
        instructions = context.adapter.instructions(item.circuit_b64)
        if isinstance(instructions, Skip):
            result.skipped.append(instructions.reason)
            continue
        result.saw(execution.at)
        measured, touched_after = _measured_qubits(instructions)
        terms = _collapsed_terms(item.observables or [], measured)
        if not measured or not (terms or touched_after):
            continue
        reasons = []
        if terms:
            reasons.append(
                f"{', '.join(f'`{t}`' for t in terms[:MAX_LISTED])} put X or Y on a measured qubit"
            )
        if touched_after:
            reasons.append(f"gates act on qubit(s) {sorted(touched_after)} after their measurement")
        message = (
            f"this Estimator circuit measures qubit(s) {sorted(measured)}, which collapses them "
            f"before the observables are estimated, and {' and '.join(reasons)}; the values are "
            "not those of the circuit without its measurements"
        )
        detail = Detail(
            next_step="Give the Estimator the circuit without measurements: "
            "`qc.remove_final_measurements(inplace=False)`, or keep the measured copy for the "
            "Sampler with `measure_all(inplace=False)`.",
            target=FindingTarget(program=item.program) if item.program else None,
            evidence={"measured_qubits": [str(q) for q in sorted(measured)], "terms": terms},
        )
        result.findings.append(make_finding("P8", "problem", message, execution.at, detail))
    return result


def _ran_gates(instructions: list[Instruction]) -> dict[str, int]:
    """Return the gates a circuit holds, each with its qubit count."""
    return {
        i.name: len(i.qubits)
        for i in instructions
        if i.name not in NOT_INSTRUCTIONS and i.name != "measure" and not i.name.startswith("save_")
    }


def _noise_finding(
    execution: Execution, noisy: dict[str, int | None], ran: dict[str, int]
) -> Finding | None:
    """Return P9's finding for one circuit, or None when its gates ran with the noise meant."""
    listed = ", ".join(f"`{name}`" for name in sorted(noisy))
    if not ran.keys() & noisy.keys():
        severity = "problem"
        message = (
            f"the noise model adds errors to {listed}, and none of the gates that ran "
            f"({', '.join(f'`{name}`' for name in sorted(ran))}) is among them, so they ran "
            "without noise"
        )
    else:
        gaps = [
            (size, sorted(n for n, s in ran.items() if s == size), absent)
            for size in sorted(set(ran.values()))
            if not any(n in noisy for n, s in ran.items() if s == size)
            and (absent := sorted(n for n, s in noisy.items() if s == size))
        ]
        if not gaps:
            return None
        severity = "warning"
        message = "; ".join(
            f"no {size}-qubit gate that ran has noise ({', '.join(f'`{n}`' for n in quiet)}), "
            f"while the noise model's {size}-qubit errors are on "
            f"{', '.join(f'`{n}`' for n in absent)}, which never ran"
            for size, quiet, absent in gaps
        )
    detail = Detail(
        next_step="Add the errors to the gates the circuit runs after transpiling (the "
        "target's basis gates), or transpile to the gates the noise model names.",
        evidence={"noise_gates": sorted(noisy), "ran_gates": sorted(ran)},
    )
    return make_finding("P9", severity, message, execution.at, detail)


def noise_on_gates_not_run(context: CheckContext) -> CheckResult:
    """P9: a noise model adds errors to gates that never ran, so the gates that did were ideal."""
    result = CheckResult()
    seen: set[tuple[str, str]] = set()
    for execution, _, item in context.index.submitted_items():
        noisy = execution.backend.noise_gates
        if not noisy or item.circuit_b64 is None or (execution.id, item.circuit_b64) in seen:
            continue
        seen.add((execution.id, item.circuit_b64))
        instructions = context.adapter.instructions(item.circuit_b64)
        if isinstance(instructions, Skip):
            result.skipped.append(instructions.reason)
            continue
        if any(i.name in CONTROL_FLOW for i in instructions):
            result.skipped.append("dynamic circuit")
            continue
        ran = _ran_gates(instructions)
        if not ran:
            continue
        result.saw(execution.at)
        finding = _noise_finding(execution, noisy, ran)
        if finding is not None:
            result.findings.append(finding)
    return result


CHECKS = [
    ("P1", stale_transpile),
    ("P3", sampled_counts),
    ("P6", added_after_run),
    ("P7", unmeasured_bits),
    ("P8", measured_estimator_circuit),
    ("P9", noise_on_gates_not_run),
]
