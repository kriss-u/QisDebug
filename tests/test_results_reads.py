"""Results hook: counts lookups made by user code are recorded with their line."""

from __future__ import annotations

from pathlib import Path

from qiskit import QuantumCircuit
from qiskit.providers.basic_provider import BasicSimulator

from _helpers import record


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
