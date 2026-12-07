"""core.query and core.locate: the read API the CLI, GUI and MCP share, and its CLI commands."""

from __future__ import annotations

import json
import math
import shutil
from dataclasses import dataclass
from pathlib import Path

import pytest
from _helpers import record, record_and_analyze, run_cli
from qiskit import QuantumCircuit, transpile
from qiskit.providers.basic_provider import BasicSimulator

from qisdebug.core import budget as budget_module
from qisdebug.core import locate, query, viewer
from qisdebug.core.checks.base import RunIndex
from qisdebug.core.checks.expectations import Expectation
from qisdebug.core.errors import QisDebugError, RunNotFoundError
from qisdebug.core.model import Run
from qisdebug.qiskit import shadow

CORPUS = Path(__file__).resolve().parent.parent / "bench" / "patterns"
HALF = 1 / math.sqrt(2)


def _loop_run() -> Run:
    def body() -> None:
        qc = QuantumCircuit(3, 3)
        for qubit in range(3):
            qc.h(qubit)
        qc.measure([0, 1, 2], [0, 1, 2])
        BasicSimulator().run(qc, shots=64, seed_simulator=1).result().get_counts()

    return record_and_analyze(body)


def _line_of(run: Run, name: str) -> int:
    op = next(op for op in run.ops if op.name == name)
    assert op.at is not None
    return op.at.line


def test_same_file_matches_suffixes() -> None:
    """A recorded path and a user path match when one is a path suffix of the other."""
    assert locate.same_file("pkg/buggy.py", "buggy.py")
    assert locate.same_file("buggy.py", "/home/u/proj/buggy.py")
    assert not locate.same_file("pkg/buggy.py", "other.py")
    assert not locate.same_file("a/buggy.py", "b/buggy.py")


def test_each_loop_turn_is_one_hit_and_one_call_is_one_hit() -> None:
    """A loop line hits once per turn; measure([0,1,2]) on one line is a single hit."""
    run = _loop_run()
    index = RunIndex(run)
    h_line, measure_line = _line_of(run, "h"), _line_of(run, "measure")
    loop = locate.hits(index, "test_query.py", h_line)
    assert [(h.iteration, h.op_start, h.op_end) for h in loop] == [(1, 0, 0), (2, 1, 1), (3, 2, 2)]
    (measure,) = locate.hits(index, "test_query.py", measure_line)
    assert (measure.op_start, measure.op_end) == (3, 5)
    second = locate.resolve(index, f"test_query.py:{h_line}#2")
    assert (second.upto, second.iteration, second.hits) == (2, 2, 3)
    assert locate.resolve(index, f"test_query.py:{h_line}").upto == 3


def _entangle(qc: QuantumCircuit) -> None:
    qc.cx(0, 1)


def _prepare(qc: QuantumCircuit) -> None:
    qc.h(0)
    _entangle(qc)


def _flip(qc: QuantumCircuit) -> None:
    qc.x(1)


def _function_run() -> Run:
    def body() -> None:
        qc = QuantumCircuit(2)
        _prepare(qc)
        _flip(qc)
        _prepare(qc)

    return record(body)


def test_a_function_anchors_each_call_of_it() -> None:
    """``file:function`` is the state after a call's last gate; ``#k`` picks the k-th call."""
    index = RunIndex(_function_run())
    calls = locate.function_hits(index, "test_query.py", "_prepare")
    assert [(h.iteration, h.op_start, h.op_end) for h in calls] == [(1, 0, 1), (2, 3, 4)]
    last = locate.resolve(index, "test_query.py:_prepare")
    assert (last.upto, last.iteration, last.hits) == (5, 2, 2)
    assert locate.resolve(index, "test_query.py:_prepare#1").upto == 2
    assert last.at is not None and last.at.function.endswith("_prepare")


def test_a_function_called_from_a_helper_counts_each_call() -> None:
    """A helper's helper is anchored too, once per call even from the same line."""
    index = RunIndex(_function_run())
    inner = locate.function_hits(index, "test_query.py", "_entangle")
    assert [(h.op_start, h.op_end) for h in inner] == [(1, 1), (4, 4)]
    with pytest.raises(locate.PointError, match="no recorded instructions came from"):
        locate.resolve(index, "test_query.py:_missing")


def test_inspect_lists_every_call_of_a_function() -> None:
    """``ops_at`` with a function shows each call as a hit and chooses the last."""
    view = query.ops_at(_function_run(), "test_query.py:_prepare")
    assert len(view.hits) == 2 and view.chosen is not None and view.chosen.iteration == 2


def test_points_by_circuit_and_errors() -> None:
    """circuit:op names an op directly; bad points raise PointError with a reason."""
    run = _loop_run()
    index = RunIndex(run)
    program = run.programs[0]
    assert locate.resolve(index, f"{program.id}:1").upto == 2
    with pytest.raises(locate.PointError, match="no recorded instructions"):
        locate.resolve(index, "test_query.py:1")
    with pytest.raises(locate.PointError, match="not file:line"):
        locate.resolve(index, "nonsense")
    with pytest.raises(locate.PointError, match="time"):
        locate.resolve(index, f"test_query.py:{_line_of(run, 'h')}#9")


def test_state_and_ops_at() -> None:
    """ops_at returns every hit, the chosen one, a circuit excerpt and the top-k state."""
    run = _loop_run()
    view = query.ops_at(run, f"test_query.py:{_line_of(run, 'h')}#2", top_k=2)
    assert len(view.hits) == 3 and view.chosen is not None and view.chosen.iteration == 2
    assert view.state is not None and view.state.num_qubits == 3
    assert len(view.state.top) == 2
    assert view.state.p1 == pytest.approx([0.5, 0.5, 0.0])
    assert {a.basis for a in view.state.top} <= {"000", "001", "010", "011"}


def _deep_run() -> Run:
    """A 4-qubit circuit of 120 gates, run so its bytes are recorded."""

    def body() -> None:
        qc = QuantumCircuit(4, 4)
        for layer in range(30):
            qc.ry(0.2 * layer, layer % 4)
            qc.cx(layer % 4, (layer + 1) % 4)
            qc.rz(0.1 * layer, (layer + 2) % 4)
            qc.cx((layer + 3) % 4, layer % 4)
        qc.measure(range(4), range(4))
        BasicSimulator().run(qc, shots=10).result()

    return record(body)


@dataclass
class _Walked:
    """A ``still_wanted`` that counts the instructions a request walks (it is asked once each)."""

    stop_after: int | None = None
    count: int = 0

    def __call__(self) -> bool:
        self.count += 1
        return self.stop_after is None or self.count <= self.stop_after


def _walked(run: Run, upto: int) -> int:
    """Return how many instructions the state after ``upto`` took to reach."""
    walked = _Walked()
    assert query.state(run, run.programs[0].id, upto, still_wanted=walked).skipped is None
    return walked.count


def test_a_state_the_cursor_left_is_kept_for_later(monkeypatch: pytest.MonkeyPatch) -> None:
    """A request no longer wanted is skipped as moved on; the state it reached is reused.

    Its progress is saved, so asking again later continues from there. (A
    long walk goes to Aer, which cannot stop part way; this one steps.)
    """
    monkeypatch.setattr(shadow, "AER_WALK", 10**6)
    run = _deep_run()
    stopped = query.state(run, run.programs[0].id, 100, still_wanted=_Walked(stop_after=50))
    assert stopped.skipped == query.MOVED_ON
    assert _walked(run, 100) == 50
    assert _walked(run, 101) == 1


def test_saved_states_stay_within_the_memory_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    """Saved states never take more than half the simulation budget; the nearest stay.

    The budget is a quarter of available memory: here, room for 3 saved
    4-qubit states. After 10, 40, 70, 100 and 101, the three nearest the
    last request remain, so the state after 45 is walked from 70, not 40.
    """
    monkeypatch.setattr(shadow, "AER_WALK", 10**6)
    monkeypatch.setattr(budget_module, "available_memory", lambda: 4 * 2 * 3 * 16 * 2**4)
    run = _deep_run()
    for upto in (10, 40, 70, 100, 101):
        _walked(run, upto)
    assert _walked(run, 45) == 25


def test_ties_go_to_the_lowest_basis_states() -> None:
    """In a uniform state the largest amplitudes listed are the first basis states."""

    def body() -> None:
        qc = QuantumCircuit(6)
        qc.h(range(6))

    run = record(body)
    view = query.state(run, run.programs[0].id, 6, top_k=4)
    assert [a.basis for a in view.top] == ["000000", "000001", "000010", "000011"]


def test_only_the_latest_position_is_wanted() -> None:
    """Requests at the cursor's position stay wanted together until the cursor moves."""
    latest = viewer.Latest()
    state, bloch = latest.want("c", 5), latest.want("c", 5)
    assert state() and bloch()
    moved = latest.want("c", 6)
    assert moved() and not state() and not bloch()


def test_state_falls_back_to_rebuilding_ops_when_nothing_was_executed() -> None:
    """A circuit never run or asserted is rebuilt from its recorded standard gates."""

    def body() -> None:
        qc = QuantumCircuit(2)
        qc.x(1)

    run = record(body)
    view = query.state(run, run.programs[0].id, 1)
    assert view.skipped is None
    assert [a.basis for a in view.top] == ["10"]


def test_check_expectations_marginals_and_distribution() -> None:
    """Marginals and distributions are checked at a line, with defaults for tolerance."""
    run = _loop_run()
    line = _line_of(run, "h")
    report = query.check_expectations(
        run,
        [
            Expectation(at=f"test_query.py:{line}#1", marginals={"0": 0.5, "1": 0.0}),
            Expectation(at=f"test_query.py:{line}#3", marginals={"2": 0.0}),
            Expectation(at=f"test_query.py:{_line_of(run, 'measure')}", distribution={"000": 1}),
        ],
    )
    assert [r.status for r in report.results] == ["pass", "fail", "fail"]
    assert report.first_failing == f"test_query.py:{line}#3"
    assert report.results[2].total_variation == pytest.approx(7 / 8)


def test_expectation_needs_exactly_one_property() -> None:
    """An expectation with no property, or two, is rejected."""
    with pytest.raises(ValueError, match="exactly one"):
        Expectation(at="x.py:1")
    with pytest.raises(ValueError, match="exactly one"):
        Expectation(at="x.py:1", state={"0": 1.0}, marginals={"0": 0.0})


def test_program_view_layers_and_groups() -> None:
    """program() gives ops in layers (wires decide the layer) and groups by function."""
    run = _loop_run()
    view = query.program(run, run.programs[0].id)
    assert view.layers[0] == [0, 1, 2]
    assert view.depth == 2 and view.executed
    assert view.groups[0].function.endswith("body")


def test_program_view_of_a_transpiled_circuit_keeps_added_instructions_in_place() -> None:
    """The transpiler's ops are read back; ops added afterwards keep their index and line."""

    def body() -> None:
        qc = QuantumCircuit(2, 2)
        qc.h(0)
        qc.cx(0, 1)
        isa = transpile(qc, basis_gates=["h", "cx"])
        isa.measure([0, 1], [0, 1])
        BasicSimulator().run(isa, shots=10, seed_simulator=1).result()

    run = record_and_analyze(body)
    output = run.transpiles[0].output
    assert output is not None
    view = query.program(run, output)
    assert [op.name for op in view.ops] == ["h", "cx", "measure", "measure"]
    assert [op.index for op in view.ops] == [0, 1, 2, 3]
    assert view.ops[0].at is None and view.ops[2].at is not None


def test_fit_cuts_the_longest_list_and_says_so() -> None:
    """Replies over the byte cap lose list tails, keeping the first entries."""
    payload = {"findings": [{"message": "x" * 200, "n": n} for n in range(100)], "id": "r"}
    fitted = query.fit(payload, 2000)
    assert len(json.dumps(fitted)) <= 2000 + 100
    assert fitted["findings"][0]["n"] == 0
    assert fitted["truncated"] == ["findings"]
    assert query.fit({"a": [1, 2]}) == {"a": [1, 2]}


@pytest.fixture(scope="module", name="corpus_runs")
def _corpus_runs(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Record p01 (buggy and fixed) and p12 (buggy) once for the CLI tests."""
    runs = tmp_path_factory.mktemp("corpus-runs")
    paths = {}
    for key, pattern, script in (
        ("p01", "p01_compose_not_inplace", "buggy.py"),
        ("p01_fixed", "p01_compose_not_inplace", "fixed.py"),
        ("p12", "p12_swapped_control", "buggy.py"),
    ):
        result = run_cli(["run", "--json", "--dir", str(runs / key), script], cwd=CORPUS / pattern)
        assert result.returncode == 0, result.stderr
        paths[key] = Path(json.loads(result.stdout[result.stdout.index('{\n  "run"') :])["run"])
    return paths


def test_resolve_run_by_path_id_prefix_and_latest(corpus_runs: dict[str, Path]) -> None:
    """A run is named by path, id, unique id prefix, or nothing (the newest)."""
    path = corpus_runs["p01"]
    directory = path.parent
    assert query.resolve_run(path) == path
    assert query.resolve_run(query.run_id(path), directory) == path
    assert query.resolve_run(query.run_id(path)[:16], directory) == path
    assert query.resolve_run(None, directory) == path
    with pytest.raises(RunNotFoundError):
        query.resolve_run("nope", directory)
    listed = query.runs(directory)
    assert [r.id for r in listed] == [query.run_id(path)] and listed[0].problems == 1


def test_finding_detail_has_scrubbed_source(corpus_runs: dict[str, Path]) -> None:
    """get_finding's payload: the finding, the marked line, and the excerpt around it."""
    _, run = query.load(corpus_runs["p01"])
    detail = query.finding_detail(run, "S1-1")
    assert detail.source is not None
    marked = [line for line in detail.source.lines if line.marked]
    assert [line.text for line in marked] == ["qc.compose(bell_pair())"]
    assert query.finding_detail(run, 1).finding.id == "S1-1"
    with pytest.raises(QisDebugError, match="no finding"):
        query.finding_by_id(run, "P2-9")


def test_source_marks_files_changed_since_the_run(
    corpus_runs: dict[str, Path], tmp_path: Path
) -> None:
    """A source file edited after recording is flagged; a deleted one is reported missing."""
    _, run = query.load(corpus_runs["p01"])
    loc = run.findings[0].at
    assert loc is not None
    copy = tmp_path / "buggy.py"
    shutil.copy(CORPUS / "p01_compose_not_inplace" / "buggy.py", copy)
    manifest = run.manifest.model_copy(update={"cwd": str(tmp_path)})
    moved = run.model_copy(update={"manifest": manifest})
    assert not query.source(moved, loc).changed_since_run
    copy.write_text(copy.read_text(encoding="utf-8") + "\n# edited\n", encoding="utf-8")
    assert query.source(moved, loc).changed_since_run
    copy.unlink()
    assert query.source(moved, loc).missing


def test_compare_finds_first_divergent_op(corpus_runs: dict[str, Path]) -> None:
    """diff pairs executions in order and names the first op that differs on each side."""
    _, buggy = query.load(corpus_runs["p01"])
    _, fixed = query.load(corpus_runs["p01_fixed"])
    diff = query.compare(buggy, fixed, "buggy", "fixed")
    assert len(diff.programs) == 1
    entry = diff.programs[0]
    assert entry.first_divergent_op == 0
    assert entry.at_a == "buggy.py:17" and entry.at_b == "fixed.py:16"
    assert entry.counts_total_variation == pytest.approx(0.5, abs=0.05)
    assert diff.findings_only_in_a == ["S1 buggy.py:16"]
    assert not query.compare(buggy, buggy).programs


def test_cli_query_commands(corpus_runs: dict[str, Path], tmp_path: Path) -> None:
    """show --finding / --at, check, runs and diff in text and JSON."""
    p01, p12 = corpus_runs["p01"], corpus_runs["p12"]
    cwd = CORPUS / "p01_compose_not_inplace"
    finding = run_cli(["show", str(p01), "--finding", "S1-1"], cwd=cwd)
    assert finding.returncode == 0 and ">   16  qc.compose(bell_pair())" in finding.stdout
    at = json.loads(run_cli(["show", str(p12), "--at", "buggy.py:8", "--json"], cwd=cwd).stdout)
    assert at["chosen"]["ops"][0]["name"] == "cx"
    assert {a["basis"] for a in at["state"]["top"]} == {"00", "01"}
    expectations = tmp_path / "e.json"
    expectations.write_text(
        json.dumps({"expectations": [{"at": "buggy.py:8", "state": {"00": HALF, "11": HALF}}]}),
        encoding="utf-8",
    )
    check = run_cli(["check", str(p12), "--expect", str(expectations)], cwd=cwd)
    assert "FAIL     buggy.py:8" in check.stdout and "first failing: buggy.py:8" in check.stdout
    listed = run_cli(["runs", "--json"], cwd=cwd, env={"QISDEBUG_DIR": str(p12.parent)})
    assert [r["id"] for r in json.loads(listed.stdout)] == [query.run_id(p12)]
    diff = run_cli(["diff", str(p01), str(corpus_runs["p01_fixed"])], cwd=cwd)
    assert "first different op 0: measure at buggy.py:17 -> h at fixed.py:16" in diff.stdout
    missing = run_cli(["show", str(p01), "--finding", "P2-9"], cwd=cwd)
    assert missing.returncode == 2 and "no finding" in missing.stderr
    bad = tmp_path / "bad.json"
    bad.write_text('{"expectations": [{"at": "x.py:1"}]}', encoding="utf-8")
    invalid = run_cli(["check", str(p12), "--expect", str(bad)], cwd=cwd)
    assert invalid.returncode == 2 and "not a valid expectations file" in invalid.stderr
