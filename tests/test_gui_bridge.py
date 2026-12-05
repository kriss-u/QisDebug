"""The window's bridge, without a window: every method is a core.query call, errors are payloads."""

from __future__ import annotations

import ast
import base64
import shutil
from pathlib import Path

import pytest
from _helpers import CORPUS, record_script

from qisdebug import gui
from qisdebug.core import query
from qisdebug.gui import bridge as bridge_module
from qisdebug.gui.bridge import Bridge
from qisdebug.gui.highlight import highlight

FAKE_TOKEN = "ghp_" + "A1b2C3d4E5" * 4
PNG = b"\x89PNG"


@pytest.fixture(scope="module", name="runs")
def _runs(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    """Record p01 (buggy, then fixed) and p13 (buggy) into one directory."""
    directory = tmp_path_factory.mktemp("bridge-runs")
    return {
        "p01": record_script("buggy.py", CORPUS / "p01_compose_not_inplace", directory),
        "p01_fixed": record_script("fixed.py", CORPUS / "p01_compose_not_inplace", directory),
        "p13": record_script("buggy.py", CORPUS / "p13_iqft_missing_swaps", directory),
    }


def test_overview_lists_findings_circuits_and_files(runs: dict[str, Path]) -> None:
    """overview: verdict counts, findings, coverage, the circuits with op counts, source files."""
    view = Bridge(runs["p01"]).overview()
    assert (view["problems"], view["warnings"]) == (1, 0)
    assert [f["id"] for f in view["findings"]] == ["S1-1"]
    assert view["coverage"]["checks"]["S1"] == "problem"
    assert view["files"] == ["buggy.py"]
    assert {p["ops"] for p in view["programs"]} >= {2}
    assert view["can_rerun"] and view["rerun_refused"] is None


def test_cursor_methods_return_query_payloads(runs: dict[str, Path]) -> None:
    """program, state, ops_at and transpile return the core.query models as dicts."""
    api = Bridge(runs["p13"])
    program = next(p for p in api.overview()["programs"] if p["executed"])
    view = api.program(program["id"])
    assert len(view["ops"]) == program["ops"] and view["depth"] > 0
    assert [g["function"].rsplit(".", 1)[-1] for g in view["groups"]][:2] == [
        "fourier_state",
        "inverse_qft",
    ]
    state = api.state(program["id"], 6)
    assert state["num_qubits"] == 3 and len(state["bloch"]) == 3
    assert sum(a["probability"] for a in state["top"]) == pytest.approx(1)
    hits = api.ops_at("buggy.py:12")
    assert len(hits["hits"]) == 3
    assert api.transpile(program["id"]) == {"transpiles": []}


def test_images_are_png(runs: dict[str, Path]) -> None:
    """bloch and drawing return base64 PNG bytes, or say why they were not drawn."""
    api = Bridge(runs["p13"])
    program = next(p for p in api.overview()["programs"] if p["executed"])
    for reply in (api.bloch(program["id"], 6, True), api.drawing(program["id"], 6, False)):
        assert base64.b64decode(reply["png_b64"]).startswith(PNG), reply
    measured = api.bloch(program["id"], program["ops"])
    assert "measures" in measured["skipped"]


def test_source_is_scrubbed_escaped_and_limited_to_recorded_files(tmp_path: Path) -> None:
    """source() reads only files the run attributes something to, scrubbed and HTML-escaped."""
    script = tmp_path / "leaky.py"
    script.write_text(
        "from qiskit import QuantumCircuit\n"
        "qc = QuantumCircuit(1, 1)\n"
        f"(qc.x(0), qc.measure(0, 0))  # <b>{FAKE_TOKEN}</b>\n",
        encoding="utf-8",
    )
    api = Bridge(record_script("leaky.py", tmp_path, tmp_path / "runs"))
    source = api.source("leaky.py")
    assert FAKE_TOKEN not in str(source)
    assert [line["marked"] for line in source["lines"]] == [False, False, True]
    assert "&lt;b&gt;" in source["html"][2] and "<b>" not in source["html"][2]
    assert source["instruction_kinds"] == {3: ["instruction", "measurement"]}
    assert "nothing recorded" in api.source("/etc/hosts")["error"]


def test_errors_come_back_as_payloads(runs: dict[str, Path]) -> None:
    """A bad finding id or point is an error payload, not an exception in the page."""
    api = Bridge(runs["p01"])
    assert "no finding" in api.finding("P2-9")["error"]
    assert "not file:line" in api.ops_at("nonsense")["error"]
    assert api.finding("S1-1")["source"]["line"] == 16


def test_runs_watch_open_and_compare(
    runs: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Runs in the same directory: the newer run of the same script, opening and comparing."""
    monkeypatch.chdir(runs["p01"].parent)
    api = Bridge(Path(runs["p01"].name))
    listed = api.runs()
    assert {r["id"] for r in listed["runs"]} == {query.run_id(p) for p in runs.values()}
    assert listed["current"] == str(runs["p01"].resolve())
    assert api.watch_runs() == {"newer": [], "source_changed": False}
    diff = api.compare(query.run_id(runs["p01_fixed"]))
    assert diff["findings_only_in_a"] == ["S1 buggy.py:16"]
    opened = api.open_run(query.run_id(runs["p13"]))
    assert opened["run_id"] == query.run_id(runs["p13"])
    assert api.runs()["current"] == str(runs["p13"].resolve())
    assert "no run" in api.open_run("missing")["error"]


def test_rerun_runs_the_script_again_and_switches(runs: dict[str, Path], tmp_path: Path) -> None:
    """rerun builds a qisdebug run command for the recorded script and opens the new file."""
    directory = tmp_path / "runs"
    directory.mkdir()
    original = directory / runs["p01"].name
    shutil.copy(runs["p01"], original)
    calls: list[tuple[list[str], Path]] = []

    def runner(command: list[str], cwd: Path) -> int:
        calls.append((command, cwd))
        shutil.copy(runs["p01"], directory / "2099-01-01T00-00-00-000-buggy.qdrun")
        return 0

    api = Bridge(original, runner)
    reply = api.rerun()
    assert len(calls) == 1
    command, cwd = calls[0]
    assert command[1:] == ["-m", "qisdebug.cli", "run", "--dir", str(directory), "buggy.py"]
    assert cwd == CORPUS / "p01_compose_not_inplace"
    assert reply["run_id"] == "2099-01-01T00-00-00-000-buggy" and reply["exit_code"] == 0
    assert "without writing a run file" in Bridge(original, lambda c, d: 1).rerun()["error"]


def test_rerun_refuses_runs_it_cannot_repeat(tmp_path: Path) -> None:
    """A secret in the arguments was redacted, so the run cannot be repeated faithfully."""
    script = tmp_path / "args.py"
    script.write_text("import qiskit\n", encoding="utf-8")
    run = record_script("args.py", tmp_path, tmp_path / "runs", "--token", FAKE_TOKEN)
    api = Bridge(run, lambda c, d: pytest.fail("must not run"))
    assert "secret" in api.overview()["rerun_refused"]
    assert "secret" in api.rerun()["error"]


def test_highlight_wraps_tokens_and_keeps_line_count() -> None:
    """Multi-line strings stay split per line; every token is escaped."""
    lines = ['x = """a', '<script>"""', "def f(): return 1  # c"]
    out = highlight(lines)
    assert len(out) == 3
    assert out[1].startswith('<span class="s">&lt;script&gt;</span>')
    assert "<script>" not in "".join(out)
    assert '<span class="k">def</span>' in out[2] and '<span class="c"># c</span>' in out[2]


def test_bridge_reads_runs_only_through_core_query() -> None:
    """The bridge imports nothing from core but query, viewer, runfile, errors and the model."""
    tree = ast.parse(Path(bridge_module.__file__).read_text(encoding="utf-8"))
    imported = {
        node.module
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.level == 2
        and node.module and node.module.startswith("core")
    }
    assert imported == {"core", "core.errors", "core.model"}


def test_open_window_needs_the_gui_extra(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without pywebview, open_window raises ExtraMissingError with the install line."""
    monkeypatch.setattr(gui.importlib.util, "find_spec", lambda name: None)
    with pytest.raises(gui.ExtraMissingError, match=r'qisdebug\[gui\]'):
        gui.open_window("x.qdrun")


def test_use_baseline_reanalyses_with_the_chosen_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Runs tab's Use as baseline: the open run is analysed again with E2 against it."""
    monkeypatch.setenv("QISDEBUG_BASELINE", "")
    p15 = CORPUS / "p15_baseline_regression"
    baseline = record_script("baseline.py", p15, tmp_path)
    edited = record_script("buggy.py", p15, tmp_path)
    api = Bridge(edited)
    assert not any(f["rule"] == "E2" for f in api.analyse()["findings"])
    overview = api.use_baseline(baseline.stem)
    assert any(f["rule"] == "E2" for f in overview["findings"])
    assert overview["baseline"] == str(baseline.resolve())


def test_comparison_opens_both_circuits_and_steps_their_states(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An E2 finding opens the baseline next to this run; the states come for both cursors."""
    monkeypatch.setenv("QISDEBUG_BASELINE", "")
    p15 = CORPUS / "p15_baseline_regression"
    baseline = record_script("baseline.py", p15, tmp_path)
    api = Bridge(record_script("buggy.py", p15, tmp_path))
    finding = next(f for f in api.use_baseline(baseline.stem)["findings"] if f["rule"] == "E2")
    assert "error" in api.compared_state(0, 0)
    compared = api.comparison(finding["id"])
    assert compared["before"]["title"] == f"baseline ({baseline.name})"
    assert compared["after"]["title"] == "this run"
    pair = api.compared_state(*compared["start"])
    assert pair["before"]["top"] and pair["after"]["top"] and pair["fidelity"] < 0.99
    assert "no finding" in api.comparison("Z9-9")["error"]


def test_copying_a_finding_hands_its_text_to_the_clipboard(
    runs: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Copying a finding gives where, what and the next step; a selection is copied as given."""
    taken: list[str] = []
    monkeypatch.setattr(bridge_module.clipboard, "copy", lambda text: taken.append(text) or True)
    api = Bridge(runs["p01"])
    reply = api.copy("finding", "S1-1")
    selection = api.copy("selection", "qc.compose(bell)")
    assert reply["copied"] and selection == {"copied": True, "text": "qc.compose(bell)"}
    first, message = reply["text"].splitlines()[:2]
    assert first.startswith("PROBLEM S1 buggy.py:") and "compose()" in message
    assert taken == [reply["text"], "qc.compose(bell)"]
    assert "error" in api.copy("finding", "S9-9") and "error" in api.copy("everything")


def test_copying_the_state_and_circuit_gives_text(
    runs: dict[str, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The state copies as kets with probabilities; the circuit as a picture of Qiskit's drawing."""
    monkeypatch.setattr(bridge_module.clipboard, "copy", lambda text: True)
    monkeypatch.setattr(bridge_module.clipboard, "copy_image", lambda png: True)
    api = Bridge(runs["p13"])
    program = next(p["id"] for p in api.overview()["programs"] if p["ops"] > 0)
    state = api.copy("state", program, 2)["text"].splitlines()
    circuit = api.copy("circuit", program, 2)
    assert state[0].startswith("State after 2 instructions") and state[1].startswith("|")
    assert "⟩  p=" in state[1] and state[-1].startswith("P(1): q0=")
    assert circuit["copied"] and base64.b64decode(circuit["image"]).startswith(b"\x89PNG")
    assert "not computed" in api.copy("state", "no-such-circuit", 1)["text"]
