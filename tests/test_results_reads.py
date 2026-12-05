"""Results hook: counts lookups made by user code are recorded with their line."""

from __future__ import annotations

import pickle
from pathlib import Path

import pytest

from qiskit import ClassicalRegister, QuantumCircuit, QuantumRegister, transpile
from qiskit.primitives import BitArray, StatevectorSampler
from qiskit.providers.basic_provider import BasicSimulator

from _helpers import record, two_registers


def _line(marker: str) -> int:
    lines = Path(__file__).read_text(encoding="utf-8").splitlines()
    return next(i for i, line in enumerate(lines, 1) if line.strip().startswith(marker))


def test_getitem_and_get_are_recorded_with_execution_and_line() -> None:
    """counts["01"] and counts.get("10") both record a read on the right execution and line."""

    def body() -> None:
        qc = QuantumCircuit(2, 2, name="reads")
        qc.x(0)
        qc.measure([0, 1], [0, 1])
        counts = BasicSimulator().run(qc, shots=10, seed_simulator=1).result().get_counts()
        assert counts["01"] == 10
        assert counts.get("10", 0) == 0

    run = record(body)
    execution = run.executions[0]
    assert [(r.key, r.item, r.execution) for r in run.reads] == [
        ("01", 0, execution.id),
        ("10", 0, execution.id),
    ]
    assert run.reads[0].at.line == _line('assert counts["01"] == 10')
    assert run.reads[1].at.line == _line('assert counts.get("10", 0) == 0')


def test_lookups_inside_qiskit_are_not_recorded() -> None:
    """Counts.most_frequent reads keys internally; that is not the user's lookup."""

    def body() -> None:
        qc = QuantumCircuit(1, 1, name="internal")
        qc.x(0)
        qc.measure(0, 0)
        BasicSimulator().run(qc, shots=5, seed_simulator=1).result().get_counts().most_frequent()

    run = record(body)
    assert run.reads == []


def test_counts_of_a_multi_circuit_run_map_to_their_item() -> None:
    """get_counts(i) on a two-circuit run tags reads with item i."""

    def body() -> None:
        first = QuantumCircuit(1, 1, name="first")
        first.measure(0, 0)
        second = QuantumCircuit(1, 1, name="second")
        second.x(0)
        second.measure(0, 0)
        result = BasicSimulator().run([first, second], shots=5, seed_simulator=1).result()
        assert result.get_counts(1)["1"] == 5

    run = record(body)
    assert [(r.key, r.item) for r in run.reads] == [("1", 1)]


def test_sampler_counts_record_reads_with_their_register() -> None:
    """``data.b.get_counts()`` lookups name register b; ``join_data()`` ones name none."""

    def body() -> None:
        pub = StatevectorSampler(seed=1).run([two_registers()], shots=10).result()[0]
        counts = pub.data["b"].get_counts()
        assert counts["01"] == 10, "register b"
        assert counts.get("10", 0) == 0
        joined = pub.join_data()
        assert isinstance(joined, BitArray)
        assert joined.get_counts().get("011") == 10

    run = record(body)
    execution = run.executions[0]
    assert [(r.key, r.creg, r.item, r.execution) for r in run.reads] == [
        ("01", "b", 0, execution.id),
        ("10", "b", 0, execution.id),
        ("011", None, 0, execution.id),
    ]
    assert run.reads[0].at.line == _line('assert counts["01"] == 10, "register b"')


def test_a_missing_sampler_key_is_still_recorded() -> None:
    """A misread key is often absent: ``counts["10"]`` raising KeyError still counts as read."""

    def body() -> None:
        counts = StatevectorSampler(seed=1).run([two_registers()], shots=10).result()[0]
        try:
            counts.data["b"].get_counts()["10"]  # pylint: disable=expression-not-assigned
        except KeyError:
            pass

    assert [(r.key, r.creg) for r in record(body).reads] == [("10", "b")]


def test_recorded_sampler_counts_behave_and_pickle_as_a_dict() -> None:
    """The counts compare equal to Qiskit's, and a pickled copy loads as a plain dict."""
    held: list[dict[str, int]] = []

    def body() -> None:
        pub = StatevectorSampler(seed=1).run([two_registers()], shots=10).result()[0]
        held.append(pub.data["b"].get_counts())

    record(body)
    counts = held[0]
    assert isinstance(counts, dict) and counts == {"01": 10}
    # The exact type is the point: a pickled copy must not need qisdebug.
    assert type(pickle.loads(pickle.dumps(counts))) is dict  # pylint: disable=unidiomatic-typecheck


def test_sampler_counts_outside_a_session_are_plain_dicts() -> None:
    """Without a session, ``get_counts`` returns exactly what Qiskit returns."""
    pub = StatevectorSampler(seed=1).run([two_registers()], shots=10).result()[0]
    # The exact type is the point: outside a session nothing is wrapped.
    assert type(pub.data["b"].get_counts()) is dict  # pylint: disable=unidiomatic-typecheck


def test_joining_some_registers_records_nothing() -> None:
    """Keys joined from a subset of several registers match no exact distribution."""
    a, b, c = (ClassicalRegister(1, name) for name in "abc")

    def body() -> None:
        qc = QuantumCircuit(QuantumRegister(3), a, b, c)
        qc.measure([0, 1, 2], [a[0], b[0], c[0]])
        pub = StatevectorSampler(seed=1).run([qc], shots=5).result()[0]
        joined = pub.join_data(["a", "b"])
        assert isinstance(joined, BitArray)
        assert joined.get_counts().get("00") == 5

    assert record(body).reads == []


def test_statevector_reads_are_recorded_with_item_and_line() -> None:
    """get_statevector() and get_statevector(i) record the item read and the user's line."""
    aer = pytest.importorskip("qiskit_aer")

    def body() -> None:
        first = QuantumCircuit(1, name="sv_first")
        first.h(0)
        first.append(aer.library.SaveStatevector(first.num_qubits), first.qubits)
        second = QuantumCircuit(1, name="sv_second")
        second.x(0)
        second.append(aer.library.SaveStatevector(second.num_qubits), second.qubits)
        backend = aer.AerSimulator(method="statevector", shots=1)
        result = backend.run([first, second]).result()
        result.get_statevector(1)
        single = backend.run(first).result()
        single.get_statevector()

    run = record(body)
    assert [(r.execution, r.item) for r in run.state_reads] == [
        (run.executions[0].id, 1),
        (run.executions[1].id, 0),
    ]
    assert run.state_reads[0].at.line == _line("result.get_statevector(1)")
    assert run.state_reads[1].at.line == _line("single.get_statevector()")


def test_a_read_by_the_circuit_before_transpile_finds_the_copy_that_ran() -> None:
    """``get_statevector(qc)`` after running ``transpile(qc)`` maps to that run, as Qiskit does."""
    aer = pytest.importorskip("qiskit_aer")

    def body() -> None:
        qc = QuantumCircuit(1, name="before_transpile")
        qc.h(0)
        qc.append(aer.library.SaveStatevector(qc.num_qubits), qc.qubits)
        backend = aer.AerSimulator(method="statevector", shots=1)
        result = backend.run(transpile(qc, backend)).result()
        result.get_statevector(qc)

    run = record(body)
    assert [(r.execution, r.item) for r in run.state_reads] == [(run.executions[0].id, 0)]
