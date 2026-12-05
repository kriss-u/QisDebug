"""Measurements at the debugger cursor and the states of unmeasured qubits."""

import io
from pathlib import Path

import pytest
from _helpers import record_script
from rich.console import Console

from qisdebug.core import query
from qisdebug.gui.bridge import Bridge
from qisdebug.tui import views


@pytest.fixture(scope="module", name="measured_run")
def _measured_run(tmp_path_factory: pytest.TempPathFactory) -> Path:
    directory = tmp_path_factory.mktemp("measurement-view")
    (directory / "partial.py").write_text(
        "from qiskit import QuantumCircuit\n"
        "from qiskit.providers.basic_provider import BasicSimulator\n"
        "qc = QuantumCircuit(2, 2)\n"
        "qc.h(0)\n"
        "qc.cx(0, 1)\n"
        "qc.measure(0, 0)\n"
        "qc.x(1)\n"
        "backend = BasicSimulator()\n"
        "backend.run(qc, shots=32, seed_simulator=7).result()\n"
        "backend.run(qc, shots=16, seed_simulator=9).result()\n"
        "qc.measure(1, 1)\n",
        encoding="utf-8",
    )
    return record_script("partial.py", directory, directory / "runs")


def test_recorded_shots_and_conditional_state_follow_the_cursor(measured_run: Path) -> None:
    """Separately show ideal branches and results collected from each executed version."""
    _, run = query.load(measured_run)
    program = run.programs[0].id
    before = query.state(run, program, 2)
    assert not before.measurements and before.remaining is None
    assert {row.basis for row in before.top} == {"00", "11"}

    partial = query.state(run, program, 3)
    assert [record.shots for record in partial.measurements] == [None]
    assert {row.bits: row.probability for row in partial.measurements[0].outcomes} == pytest.approx(
        {"00": 0.5, "01": 0.5}
    )
    assert partial.remaining and partial.remaining.qubits == [1]
    assert {branch.bits: branch.top[0].basis for branch in partial.remaining.branches} == {
        "00": "0", "01": "1",
    }

    executed = query.state(run, program, 4)
    assert [record.shots for record in executed.measurements] == [32, 16]
    for measurement, execution in zip(executed.measurements, run.executions):
        counts = execution.items[0].counts
        assert {row.bits: row.count for row in measurement.outcomes} == counts
        assert sum(row.probability for row in measurement.outcomes) == pytest.approx(1)
    assert executed.remaining is not None
    assert {branch.bits: branch.top[0].basis for branch in executed.remaining.branches} == {
        "00": "1", "01": "0",
    }
    branch = next(branch for branch in executed.remaining.branches if branch.bits == "00")
    assert branch.bloch[0] == pytest.approx((0, 0, -1))

    late = query.state(run, program, 5)
    assert late.measurements == executed.measurements and late.remaining is None
    assert "Earlier recorded outcomes after instruction 4" in query.state_text(late)


def test_both_view_payloads_include_histogram_data_and_remaining_state(measured_run: Path) -> None:
    """The bridge and terminal deliver shot totals, counts, probabilities and Bloch vectors."""
    api = Bridge(measured_run)
    program = api.overview()["programs"][0]["id"]
    payload = api.state(program, 4)
    assert payload["measurements"][0]["shots"] == 32
    assert payload["remaining"]["qubits"] == [1]

    run = query.load(measured_run)[1]
    state = query.state(run, program, 4)
    output = io.StringIO()
    Console(file=output, width=50).print(views.state(state, run.programs[0]))
    text = output.getvalue()
    assert "32 shots" in text and "Count" in text and "█" in text and "%" in text
    assert "Remaining qubits" in text and "Ideal simulation" in text
    assert "Bloch vectors" in text
    assert "Bloch (0.000, 0.000, -1.000)" in views.state_text(state)


def test_terminal_uses_distinct_probability_bar_colors(measured_run: Path) -> None:
    """Measurement bars keep their color in the narrow layout."""
    _, run = query.load(measured_run)
    program = run.programs[0]

    def colors(upto: int, width: int) -> set[str]:
        console = Console(file=io.StringIO(), width=width, color_system="truecolor")
        rendered = views.state(query.state(run, program.id, upto), program)
        return {
            segment.style.color.name
            for segment in console.render(rendered)
            if "█" in segment.text and segment.style is not None and segment.style.color is not None
        }

    current = colors(2, 50)
    measured = colors(4, 26)
    assert current == {views.STATE_BAR_COLOR}
    assert measured == {views.MEASUREMENT_BAR_COLOR}
    after = colors(4, 50)
    assert after == {views.MEASUREMENT_BAR_COLOR, views.REMAINING_BAR_COLOR}
    assert len(current | after) == 3


def test_copy_includes_all_outcomes_beyond_the_preview(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Both clipboard formats include every ideal or recorded row, with full bitstrings."""
    (tmp_path / "many.py").write_text(
        "from qiskit import QuantumCircuit\n"
        "from qiskit.providers.basic_provider import BasicSimulator\n"
        "qc = QuantumCircuit(7, 7)\n"
        "qc.h(range(7))\n"
        "qc.measure(range(7), range(7))\n"
        "BasicSimulator().run(qc, shots=2048, seed_simulator=7).result()\n",
        encoding="utf-8",
    )
    path = record_script("many.py", tmp_path, tmp_path / "runs")
    _, run = query.load(path)
    program = run.programs[0].id
    recorded = run.executions[0].items[0].counts
    assert recorded and len(recorded) == 128
    ideal = {format(index, "07b"): None for index in range(64)}
    copied: list[str] = []
    monkeypatch.setattr(
        "qisdebug.gui.bridge.clipboard.copy", lambda text: copied.append(text) or True,
    )
    api = Bridge(path)

    for upto, counts in ((13, ideal), (14, recorded)):
        view = query.state(run, program, upto, 16)
        result, = view.measurements
        assert (len(result.outcomes), result.omitted) == (16, len(counts) - 16)
        assert api.copy("state", program, upto)["copied"]
        expected = {
            f"{bits}  {count:,}  {count / 2048:.2%}" if count is not None else f"{bits}  1.56%"
            for bits, count in counts.items()
        }
        for text in (copied[-1], views.state_text(view)):
            assert expected <= set(text.splitlines())
            assert "more outcomes" not in text
