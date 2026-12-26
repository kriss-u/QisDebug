"""Circuits given their parameter values after transpiling, traced back to what was transpiled."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

import numpy as np
import pytest
from _helpers import record, record_and_analyze, rules
from qiskit import QuantumCircuit, transpile
from qiskit.circuit import Parameter, ParameterVector
from qiskit.primitives import StatevectorEstimator, StatevectorSampler
from qiskit.providers.basic_provider import BasicSimulator
from qiskit.quantum_info import SparsePauliOp

from qisdebug.core.checks.base import RunIndex
from qisdebug.core.model import Run

A, B = Parameter("a"), Parameter("b")
BASIS = ["cx", "rz", "sx", "x"]


def _pair(measured: bool = True) -> QuantumCircuit:
    qc = QuantumCircuit(2, 2)
    qc.ry(A, 0)
    qc.ry(2 * B, 1)
    if measured:
        qc.measure([0, 1], [0, 1])
    return qc


def _simulate(circuit: QuantumCircuit) -> None:
    BasicSimulator().run(circuit, shots=200, seed_simulator=7).result().get_counts()


def _compared(run: Run) -> bool:
    """Return whether the counts of every run were compared with the exact ones."""
    state = run.coverage.checks["P3"]
    return state.startswith("ok") and "skipped" not in state


def _bound_at_once(isa: QuantumCircuit) -> QuantumCircuit:
    return isa.assign_parameters({A: 0.4, B: 1.1})


def _bound_by_list(isa: QuantumCircuit) -> QuantumCircuit:
    return isa.assign_parameters([0.4, 1.1])


def _bound_in_steps(isa: QuantumCircuit) -> QuantumCircuit:
    return isa.assign_parameters({A: 0.4}).copy().assign_parameters({"b": 1.1})


def _bound_in_place(isa: QuantumCircuit) -> QuantumCircuit:
    isa.assign_parameters({A: 0.4, B: 1.1}, inplace=True)
    return isa


@pytest.mark.parametrize(
    "bind", [_bound_at_once, _bound_by_list, _bound_in_steps, _bound_in_place]
)
def test_a_bound_run_is_traced_to_its_source(
    bind: Callable[[QuantumCircuit], QuantumCircuit],
) -> None:
    """However the values are given, the source is found, with the values in its parameters."""

    def body() -> None:
        _simulate(bind(transpile(_pair(), basis_gates=BASIS)))

    run = record_and_analyze(body)
    index = RunIndex(run)
    item = run.executions[0].items[0]
    transpiled = index.transpile_of(item.program)
    assert transpiled is not None and item.source_version == transpiled.input_version
    assert index.bound_since_transpile(item) == {"a": 0.4, "b": 1.1}
    logical = index.logical_ops(item)
    assert logical is not None and logical[0] == transpiled.input
    assert [op.params for op in logical[1][:2]] == [[0.4], ["2*b (b=1.1)"]]
    assert run.findings == []
    assert _compared(run), run.coverage.checks


def test_gates_added_after_the_transpile_are_reported_for_a_bound_run() -> None:
    """P1 fires when the source grew between its transpile and the run of a bound copy."""

    def body() -> None:
        qc = _pair()
        isa = transpile(qc, basis_gates=BASIS)
        qc.x(0)
        _simulate(isa.assign_parameters({A: 0.4, B: 1.1}))

    assert ("P1", "problem") in rules(record_and_analyze(body))


@pytest.mark.parametrize("derive", ["bind", "copy"])
def test_measurements_added_before_deriving_are_not_missed(derive: str) -> None:
    """``measure_all()`` on the transpiled circuit counts even when a derived circuit ran."""

    def body() -> None:
        isa = transpile(_pair(measured=False), basis_gates=BASIS)
        if derive == "copy":
            isa.assign_parameters({A: 0.4, B: 1.1}, inplace=True)
        isa.measure_all()
        _simulate(isa.copy() if derive == "copy" else _bound_at_once(isa))

    run = record_and_analyze(body)
    assert RunIndex(run).added_after_transpile(run.executions[0].items[0])
    assert not [found for found in run.findings if found.rule in ("P3", "P4", "P7")]


def test_a_parameter_the_transpiler_dropped_does_not_stop_the_comparison() -> None:
    """An ``rz`` just before a measurement goes away; the rest is still compared."""

    def circuit() -> QuantumCircuit:
        qc = QuantumCircuit(1, 1)
        qc.ry(B, 0)
        qc.rz(A, 0)
        qc.measure(0, 0)
        return qc

    def bound() -> None:
        isa = transpile(circuit(), BasicSimulator(), optimization_level=2)
        assert [p.name for p in isa.parameters] == ["b"]
        _simulate(isa.assign_parameters({B: 1.1}))

    def in_pub() -> None:
        isa = transpile(circuit(), BasicSimulator(), optimization_level=2)
        pub: Any = (isa, [1.1])
        StatevectorSampler(seed=7).run([pub], shots=500).result()

    for body in (bound, in_pub):
        run = record_and_analyze(body)
        assert run.findings == []
        assert _compared(run), run.coverage.checks


def test_some_values_bound_and_the_rest_given_with_the_run() -> None:
    """A parameter still free in the circuit that ran takes its values from the PUB."""

    def body() -> None:
        isa = transpile(_pair(), basis_gates=BASIS).assign_parameters({A: 0.4})
        pub: Any = (isa, [[0.3], [1.1]])
        StatevectorSampler(seed=7).run([pub], shots=500).result()

    run = record_and_analyze(body)
    assert run.findings == []
    assert _compared(run), run.coverage.checks


def test_a_mapped_observable_on_a_bound_circuit_is_quiet() -> None:
    """S7 fires on a bound circuit only for an observable that was not mapped."""

    def body(mapped: bool) -> Callable[[], None]:
        def estimate() -> None:
            isa = transpile(
                _pair(measured=False),
                coupling_map=[[0, 1], [1, 2]],
                basis_gates=BASIS,
                initial_layout=[2, 1],
            )
            observable = SparsePauliOp("IZ").apply_layout(isa.layout)
            wrong = SparsePauliOp("IIZ")
            StatevectorEstimator().run(
                [(_bound_at_once(isa), observable if mapped else wrong)]
            ).result()

        return estimate

    assert rules(record_and_analyze(body(mapped=True))) == []
    assert ("S7", "problem") in rules(record_and_analyze(body(mapped=False)))


def test_the_values_given_are_recorded_beside_the_order() -> None:
    """Vectors, names, arrays and lists are read; other parameters and iterators are not."""
    vector = ParameterVector("w", 2)

    def body() -> None:
        qc = QuantumCircuit(1)
        qc.rx(vector[0], 0)
        qc.rz(vector[1], 0)
        values: list[Any] = [
            {vector: [1, 2]},
            {vector: np.array([1.0, 2.0])},
            {vector[1]: 2.0},
            [1, 2],
            {vector[0]: A, vector[1]: 1.0},
            iter([1.0, 2.0]),
        ]
        for value in values:
            qc.assign_parameters(value)

    edges = [edge for edge in record(body).lineage if edge.via == "assign_parameters"]
    assert [edge.parameter_values for edge in edges] == [
        [1.0, 2.0],
        [1.0, 2.0],
        [None, 2.0],
        [1.0, 2.0],
        None,
        None,
    ]
    assert all(edge.parameter_order == ["w[0]", "w[1]"] for edge in edges)
    assert not edges[4].same_gates and not edges[5].same_gates


@pytest.mark.parametrize(("angles", "found"), [((0.0, 1.0), []), ((0.0,), [("S9", "warning")])])
@pytest.mark.parametrize("bound_first", [True, False])
def test_the_zero_of_a_sweep_is_not_an_idle_circuit(
    angles: tuple[float, ...], found: list[tuple[str, str]], bound_first: bool
) -> None:
    """S9 is quiet at angle 0 when another angle in the run changes the state."""

    def body() -> None:
        qc = QuantumCircuit(2, 2)
        qc.ry(A, 0)
        qc.cx(0, 1)
        qc.measure([0, 1], [0, 1])
        for angle in angles:
            if bound_first:
                _simulate(qc.assign_parameters({A: angle}))
            else:
                _simulate(transpile(qc, basis_gates=BASIS).assign_parameters({A: angle}))

    assert rules(record_and_analyze(body)) == found


class _SizedIterator:
    """An iterator that knows its length, as some libraries' readers do."""

    def __init__(self, values: list[float]) -> None:
        self._values = list(values)

    def __len__(self) -> int:
        return len(self._values)

    def __iter__(self) -> _SizedIterator:
        return self

    def __next__(self) -> float:
        if not self._values:
            raise StopIteration
        return self._values.pop(0)


def test_values_that_can_be_read_once_are_left_for_the_users_call() -> None:
    """Recording reads no iterator, on its own or as a vector's values, even one with a length."""
    vector = ParameterVector("w", 2)
    left: list[int] = []

    def body() -> None:
        qc = QuantumCircuit(1)
        qc.rx(vector[0], 0)
        qc.rz(vector[1], 0)
        values: Any = _SizedIterator([1.0, 2.0])
        left.append(qc.assign_parameters(values).num_parameters)
        keyed: Any = {vector: _SizedIterator([1.0, 2.0])}
        left.append(qc.assign_parameters(keyed).num_parameters)

    edges = [edge for edge in record(body).lineage if edge.via == "assign_parameters"]
    assert left == [0, 0]
    assert [edge.parameter_values for edge in edges] == [None, None]


def test_a_transpile_that_drops_every_parameter_is_still_compared() -> None:
    """With nothing left to bind, the source's own parameters still get a value."""

    def body() -> None:
        qc = QuantumCircuit(1, 1)
        qc.h(0)
        qc.rz(A, 0)
        qc.measure(0, 0)
        isa = transpile(qc, BasicSimulator(), optimization_level=2)
        assert not isa.parameters
        _simulate(isa)

    run = record_and_analyze(body)
    assert run.findings == []
    assert _compared(run), run.coverage.checks


def test_a_working_circuit_does_not_hide_an_unrelated_idle_one() -> None:
    """S9 is quiet only for values of one circuit, not for any circuit with like-named gates."""

    def body() -> None:
        swap = np.eye(4)[[0, 2, 1, 3]]
        flip = np.eye(4)[[3, 1, 2, 0]]
        for matrix in (swap, flip):
            qc = QuantumCircuit(2, 2)
            qc.unitary(matrix, [0, 1])
            qc.measure([0, 1], [0, 1])
            _simulate(qc)

    assert rules(record_and_analyze(body)) == [("S9", "warning")]
