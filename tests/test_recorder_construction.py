"""Construction hook: every append path, attribution to the user's line, lineage."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from hypothesis import given, settings
from hypothesis import strategies as st
from qiskit import QuantumCircuit
from qiskit.circuit import Parameter
from qiskit.quantum_info import Statevector

from _helpers import ops_of, program_named, record

THIS_FILE = "test_recorder_construction.py"


def _line_of(marker: str, exact: bool = False) -> int:
    """Return the line in this file holding ``marker``, or equal to it when ``exact``."""
    lines = Path(__file__).read_text(encoding="utf-8").splitlines()
    return next(
        i
        for i, line in enumerate(lines, 1)
        if "_line_of(" not in line and (line.strip() == marker if exact else marker in line)
    )


def test_gate_methods_broadcast_and_measure_are_recorded_with_their_lines() -> None:
    """h, cx, rz with a parameter, broadcasting and measure each land as ops on the right line."""
    theta = Parameter("theta")

    def body() -> None:
        qc = QuantumCircuit(3, 3, name="gates")
        qc.h(range(3))
        qc.cx(0, 1)
        qc.rz(theta, 2)
        qc.measure([0, 1], [0, 1])

    run = record(body)
    ops = ops_of(run, program_named(run, "gates"))
    assert [(o.name, o.qubits, o.clbits) for o in ops] == [
        ("h", [0], []),
        ("h", [1], []),
        ("h", [2], []),
        ("cx", [0, 1], []),
        ("rz", [2], []),
        ("measure", [0], [0]),
        ("measure", [1], [1]),
    ]
    assert ops[4].params == ["theta"]
    assert {Path(o.at.file).name for o in ops if o.at} == {THIS_FILE}
    assert ops[0].at is not None and ops[0].at.line == _line_of("qc.h(range(3))")
    assert ops[0].at.function.endswith("body")


def test_helper_function_gates_carry_the_helper_line_and_the_caller() -> None:
    """Gates added in a user helper point at the helper, with the calling line as a caller."""

    def bell(qc: QuantumCircuit) -> None:
        qc.h(0)
        qc.cx(0, 1)

    def body() -> None:
        qc = QuantumCircuit(2, name="helper")
        bell(qc)

    run = record(body)
    ops = ops_of(run, program_named(run, "helper"))
    assert [o.name for o in ops] == ["h", "cx"]
    assert ops[0].at is not None and ops[0].at.function.endswith("bell")
    assert ops[0].callers and ops[0].callers[0].line == _line_of("        bell(qc)")


def test_qiskit_internal_circuits_are_not_recorded() -> None:
    """Gate definitions, Statevector and to_gate build circuits that are not the user's."""

    def body() -> None:
        qc = QuantumCircuit(2, name="outer")
        qc.crz(0.3, 0, 1)
        sub = QuantumCircuit(2, name="sub")
        sub.h(0)
        qc.append(sub.to_gate(), [0, 1])
        Statevector(qc)

    run = record(body)
    assert sorted(p.name or "" for p in run.programs) == ["outer", "sub"]
    assert [o.name for o in ops_of(run, program_named(run, "outer"))] == ["crz", "sub"]
    assert all(run.coverage.op_count_match.values())


def test_control_flow_block_is_recorded_as_one_op() -> None:
    """A with-block if_test appears as the single if_else op the circuit ends up holding."""

    def body() -> None:
        qc = QuantumCircuit(2, 1, name="flow")
        qc.measure(0, 0)
        with qc.if_test((qc.clbits[0], 1)):
            qc.x(1)

    run = record(body)
    assert [o.name for o in ops_of(run, program_named(run, "flow"))] == ["measure", "if_else"]
    assert all(run.coverage.op_count_match.values())


def test_compose_inplace_records_ops_and_not_inplace_derives_a_program() -> None:
    """compose(inplace=True) adds ops to the target; without inplace it creates a linked child."""

    def body() -> None:
        sub = QuantumCircuit(2, name="sub")
        sub.h(0)
        target = QuantumCircuit(2, name="target")
        target.compose(sub, inplace=True)
        target.compose(sub)

    run = record(body)
    (edge,) = [e for e in run.lineage if e.via == "compose"]
    target = next(p for p in run.programs if p.id == edge.parent)
    assert target.name == "target"
    assert [(o.name, o.origin) for o in ops_of(run, target)] == [("h", "compose")]
    assert edge.other == program_named(run, "sub").id
    assert [o.origin for o in run.ops if o.program == edge.child] == ["derived", "derived"]
    assert edge.at is not None and edge.at.line == _line_of("target.compose(sub)", exact=True)


def test_copy_and_assign_parameters_create_new_programs() -> None:
    """A copy never shares identity with its source; positional binding records Qiskit's order."""
    theta, alpha = Parameter("theta"), Parameter("alpha")

    def body() -> None:
        qc = QuantumCircuit(1, name="base")
        qc.ry(theta, 0)
        qc.rz(alpha, 0)
        copied = qc.copy()
        copied.x(0)
        qc.assign_parameters([np.pi, 0.0])

    run = record(body)
    copies = [e for e in run.lineage if e.via == "copy"]
    binds = [e for e in run.lineage if e.via == "assign_parameters"]
    assert len(copies) == 1 and copies[0].child != copies[0].parent
    base = next(p for p in run.programs if p.id == copies[0].parent)
    assert binds[0].parent == base.id
    child_ops = [o for o in run.ops if o.program == copies[0].child]
    assert [o.name for o in child_ops] == ["ry", "rz", "x"]
    assert [o.name for o in ops_of(run, base)] == ["ry", "rz"]
    assert binds[0].positional_binding is True and binds[0].parameter_order == ["alpha", "theta"]


def test_measure_all_not_inplace_records_the_measurements_on_the_copy() -> None:
    """``measure_all(inplace=False)`` copies, then measures the copy: both land on the copy."""

    def body() -> None:
        qc = QuantumCircuit(2, name="base")
        qc.h(0)
        qc.cx(0, 1)
        qc.measure_all(inplace=False)

    run = record(body)
    (edge,) = [e for e in run.lineage if e.via == "copy"]
    base = next(p for p in run.programs if p.id == edge.parent)
    added = [o for o in run.ops if o.program == edge.child and o.origin == "append"]
    assert [o.name for o in added] == ["barrier", "measure", "measure"]
    assert {o.at.line for o in added if o.at} == {_line_of("qc.measure_all(inplace=False)")}
    assert [o.name for o in ops_of(run, base)] == ["h", "cx"]
    assert all(run.coverage.op_count_match.values())


def test_remove_final_measurements_not_inplace_derives_the_gates_it_keeps() -> None:
    """The copy it returns holds the gates only; in place, the leftover record is reported."""

    def body() -> None:
        qc = QuantumCircuit(2, 2, name="base")
        qc.h(0)
        qc.cx(0, 1)
        qc.measure([0, 1], [0, 1])
        qc.remove_final_measurements(inplace=False)
        qc.remove_final_measurements()

    run = record(body)
    [edge] = [e for e in run.lineage if e.via == "remove_final_measurements"]
    assert [o.name for o in run.ops if o.program == edge.child] == ["h", "cx"]
    base = next(p for p in run.programs if p.id == edge.parent)
    assert [o.name for o in ops_of(run, base)] == ["h", "cx", "measure", "measure"]
    assert any("changed the circuit in place" in e.message for e in run.coverage.hook_errors)


def test_circuit_built_before_start_counts_only_new_ops() -> None:
    """A circuit built before start() is tracked from its current length."""
    early = QuantumCircuit(1, name="early")
    early.h(0)

    run = record(lambda: early.x(0))
    program = program_named(run, "early")
    assert [o.name for o in ops_of(run, program)] == ["x"]
    assert [o.index for o in ops_of(run, program)] == [1]
    assert run.coverage.op_count_match[program.id]


@settings(max_examples=25, deadline=None)
@given(st.lists(st.sampled_from(["h", "x", "cx", "rz", "measure"]), min_size=1, max_size=30))
def test_any_gate_sequence_is_recorded_exactly(sequence: list[str]) -> None:
    """For random gate sequences, recorded ops equal circuit.data, name for name."""

    built: list[QuantumCircuit] = []

    def body() -> None:
        qc = QuantumCircuit(2, 2, name="random")
        built.append(qc)
        for gate in sequence:
            if gate == "cx":
                qc.cx(0, 1)
            elif gate == "rz":
                qc.rz(0.5, 1)
            elif gate == "measure":
                qc.measure(0, 0)
            else:
                getattr(qc, gate)(0)

    run = record(body)
    expected = [i.operation.name for i in built[0].data]
    assert [o.name for o in ops_of(run, program_named(run, "random"))] == expected
    assert all(run.coverage.op_count_match.values())


QASM = 'OPENQASM 2.0;\ninclude "qelib1.inc";\nqreg q[1];\ncreg c[1];\nh q[0];\nmeasure q -> c;'


def test_a_static_constructor_called_on_a_circuit_derives_from_it() -> None:
    """``qc.from_qasm_str`` is recorded as derived from ``qc``; the class call is not.

    Both record the loaded circuit's instructions, at the line that loaded it.
    """

    def body() -> None:
        QuantumCircuit.from_qasm_str(QASM)
        holder = QuantumCircuit(1, name="holder")
        holder.from_qasm_str(QASM)

    run = record(body)
    loaded_line = _line_of("QuantumCircuit.from_qasm_str(QASM)", exact=True)
    assert [o.name for o in run.ops if o.at and o.at.line == loaded_line] == ["h", "measure"]
    assert all(run.coverage.op_count_match.values())
    (edge,) = [e for e in run.lineage if e.via == "from_qasm_str"]
    assert edge.parent == program_named(run, "holder").id
    assert edge.at is not None and edge.at.line == _line_of("holder.from_qasm_str(QASM)")
    assert [o.name for o in run.ops if o.program == edge.child] == ["h", "measure"]


def test_static_constructors_are_static_again_after_the_session() -> None:
    """Restoring a patched staticmethod keeps it static, so instance calls still work after."""
    record(lambda: QuantumCircuit(1).from_qasm_str(QASM))
    import inspect

    assert isinstance(inspect.getattr_static(QuantumCircuit, "from_qasm_str"), staticmethod)
    assert len(QuantumCircuit(1).from_qasm_str(QASM).data) == 2
