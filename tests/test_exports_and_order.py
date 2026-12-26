"""S17 (exports), C5 (marginal_counts), S6 on operators, and circuits QPY cannot store as is."""

from __future__ import annotations

import io
from collections.abc import Callable
from typing import Any

import numpy as np
import pytest
from _helpers import record, record_and_analyze
from qiskit import QuantumCircuit, qasm3, qpy, result
from qiskit.circuit import Gate, Parameter
from qiskit.circuit.library import StatePreparation
from qiskit.quantum_info import Operator, SparsePauliOp
from qiskit.transpiler import CouplingMap, PassManager
from qiskit.transpiler.passes import ApplyLayout, FullAncillaAllocation, SetLayout

from qisdebug.core.model import Finding, Run
from qisdebug.qiskit import convert

LINE = CouplingMap.from_line(2)
AMPLITUDES = np.sqrt([0.1, 0.2, 0.3, 0.4]).tolist()


def _rule(run: Run, rule: str) -> list[Finding]:
    """Return ``run``'s findings of ``rule``."""
    return [f for f in run.findings if f.rule == rule]


def _inverse() -> QuantumCircuit:
    """Return an inverted state preparation on two qubits."""
    qc = QuantumCircuit(2)
    qc.append(StatePreparation(AMPLITUDES).inverse(), [0, 1])
    return qc


def _nested() -> QuantumCircuit:
    """Return an inverted state preparation inside a gate of the user's own."""
    qc = QuantumCircuit(3)
    qc.h(0)
    qc.append(_inverse().to_gate(), [2, 1])
    return qc


def _in_block() -> QuantumCircuit:
    """Return an inverted state preparation inside an ``if_test``."""
    qc = QuantumCircuit(2, 1)
    qc.measure(0, 0)
    with qc.if_test((qc.clbits[0], 1)):
        qc.append(StatePreparation(AMPLITUDES).inverse(), [0, 1])
    return qc


def _own_gate(first: Any, second: Any) -> QuantumCircuit:
    """Return a circuit holding RX(first) RZ(second) as one gate that keeps this order."""
    gate = Gate("tilt", 1, [first, second])
    definition = QuantumCircuit(1)
    definition.rx(first, 0)
    definition.rz(second, 0)
    gate.definition = definition
    qc = QuantumCircuit(1)
    qc.append(gate, [0])
    return qc


@pytest.mark.parametrize("build", [_inverse, _nested])
def test_recorded_bytes_keep_an_inverted_state_preparation(
    build: Callable[[], QuantumCircuit],
) -> None:
    """qisdebug's own copy of the circuit does what the circuit does (Qiskit #17000)."""
    circuit = build()
    before = Operator(circuit)
    data = convert.qpy_b64(circuit)
    assert data is not None
    loaded = convert.circuit_from_b64(data)
    assert Operator(loaded).equiv(before)
    assert Operator(circuit) == before
    assert len(loaded.data) == len(circuit.data)


def test_recorded_bytes_keep_it_inside_a_block() -> None:
    """Control-flow blocks are searched too."""
    data = convert.qpy_b64(_in_block())
    assert data is not None
    (block, *_rest) = convert.circuit_from_b64(data).data[1].operation.blocks
    assert Operator(block.data[0].operation).equiv(Operator(_inverse()))


def test_a_circuit_qpy_stores_correctly_is_not_copied() -> None:
    """The common case hands Qiskit the user's circuit itself."""
    qc = QuantumCircuit(2)
    qc.h(0)
    qc.append(StatePreparation(AMPLITUDES), [0, 1])
    # A private helper: whether it copied cannot be seen from the bytes.
    assert convert._storable(qc) is qc  # pylint: disable=protected-access


@pytest.mark.parametrize("build", [_inverse, _nested, _in_block])
def test_qpy_dump_of_an_inverted_state_preparation_is_a_problem(
    build: Callable[[], QuantumCircuit],
) -> None:
    """Reported at the dump, wherever in the circuit the gate is."""
    (finding,) = _rule(record_and_analyze(lambda: qpy.dump(build(), io.BytesIO())), "S17")
    assert finding.severity == "problem"
    assert "`state_preparation_dg` loads back as `state_preparation`" in finding.message


def test_exports_that_change_nothing_are_quiet() -> None:
    """Ordinary circuits, and a gate whose parameters are already in name order, pass."""
    a, b = Parameter("a"), Parameter("b")

    def body() -> None:
        plain = QuantumCircuit(1)
        plain.u(b, a, 0.5, 0)
        qpy.dump([plain, _own_gate(b, a)], io.BytesIO())
        qasm3.dumps(plain)
        qasm3.dumps(_own_gate(a, b))
        qasm3.dumps(_own_gate(0.5, 0.25))

    run = record_and_analyze(body)
    assert len(run.exports) == 4 and run.coverage.hooks["exports"] is True
    assert not _rule(run, "S17")


def test_qasm3_export_exchanging_parameters_is_a_problem() -> None:
    """Both writers are covered, and the text the user gets is Qiskit's own."""
    a, b = Parameter("a"), Parameter("b")
    texts: list[str] = []

    def body() -> None:
        texts.append(qasm3.dumps(_own_gate(b, a)))
        qasm3.dump(_own_gate(b, a), io.StringIO())

    assert len(_rule(record_and_analyze(body), "S17")) == 2
    assert texts == [qasm3.dumps(_own_gate(b, a))]


def test_marginal_counts_order_is_reported_only_when_it_matters() -> None:
    """A warning when the order asked for would read differently, once per line."""

    def body() -> None:
        for _ in range(2):
            result.marginal_counts({"001": 5, "111": 3}, [2, 0])
        result.marginal_counts({"001": 5, "111": 3}, [0, 2])
        result.marginal_counts({"101": 5, "000": 3}, [2, 0])
        result.marginal_counts({"001": 5}, None)
        result.marginal_counts({"001": 5, "111": 3}, indices=[0, 1])

    run = record_and_analyze(body)
    assert [note.same_either_way for note in run.marginals] == [False, False, True, True, True]
    (finding,) = _rule(run, "C5")
    assert finding.severity == "warning" and "[0, 2]" in finding.message


def test_a_list_given_to_an_operator_is_a_problem_and_a_dict_is_not() -> None:
    """One parameter has only one order; a dict names each parameter."""
    a, b = Parameter("a"), Parameter("b")

    def body() -> None:
        two = SparsePauliOp(["X", "Z"], np.array([1 * a, 1 * b]))
        two.assign_parameters([1.0, 2.0])
        two.assign_parameters({a: 1.0, b: 2.0})
        SparsePauliOp(["X"], np.array([1 * a])).assign_parameters([1.0])

    run = record(body)
    assert [note.fixed_order for note in run.operator_bindings] == [False, True]
    analysed = record_and_analyze(body)
    assert [f.severity for f in _rule(analysed, "S6")] == ["problem"]


def test_a_stored_copy_keeps_the_transpile_layout() -> None:
    """The copy made for an inverted preparation still says where each qubit went."""
    qc = QuantumCircuit(2)
    qc.append(StatePreparation(AMPLITUDES).inverse(), [0, 1])
    pass_manager = PassManager([SetLayout([1, 0]), FullAncillaAllocation(LINE), ApplyLayout()])
    placed = pass_manager.run(qc)
    data = convert.qpy_b64(placed)
    assert data is not None
    loaded = convert.circuit_from_b64(data)
    assert "state_preparation_dg" in loaded.count_ops()
    assert placed.layout is not None and loaded.layout is not None
    assert loaded.layout.initial_index_layout() == placed.layout.initial_index_layout()
