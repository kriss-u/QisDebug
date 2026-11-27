"""Stage 1 exit check: every corpus script records completely, each op on a real line."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from _helpers import latest_run, run_cli

CORPUS = Path(__file__).resolve().parent.parent / "bench" / "patterns"
CASES = sorted(
    (directory, script)
    for directory in CORPUS.iterdir()
    if directory.is_dir()
    for script in ("buggy.py", "fixed.py", "script.py")
    if (directory / script).exists()
)


@pytest.mark.parametrize(
    ("directory", "script"), CASES, ids=lambda value: getattr(value, "name", value)
)
def test_corpus_script_records_completely(directory: Path, script: str, tmp_path: Path) -> None:
    """Every layer attaches, no hook errors, op counts match, and ops sit on real lines."""
    expected = json.loads((directory / "expected.json").read_text(encoding="utf-8"))
    if "aer" in expected.get("requires", []) and importlib.util.find_spec("qiskit_aer") is None:
        pytest.skip("needs qiskit-aer")
    run_dir = tmp_path / "runs"
    result = run_cli(
        ["run", "--dir", str(run_dir), script, *expected.get("argv", [])],
        cwd=directory,
        env=expected.get("env"),
    )
    assert result.returncode == 0, result.stderr
    run = latest_run(run_dir)

    assert all(run.coverage.hooks.values()), run.coverage.hooks
    assert run.coverage.missing_targets == []
    assert run.coverage.hook_errors == []
    assert run.coverage.op_count_match and all(run.coverage.op_count_match.values())
    assert run.ops and run.executions
    for op in run.ops:
        assert op.at is not None, op
        source = directory / op.at.file
        assert source.exists(), op.at
        line = source.read_text(encoding="utf-8").splitlines()[op.at.line - 1]
        assert line.strip() and not line.strip().startswith("#"), (op.at, line)
