"""Stage 1 exit check: every corpus script records completely, each op on a real line."""

from __future__ import annotations

from pathlib import Path

import pytest

from _helpers import CORPUS, CorpusRecorder, corpus_case, run_summary

from qisdebug import load_run

CASES = sorted(
    (directory, script)
    for directory in CORPUS.iterdir()
    if directory.is_dir()
    for script in ("buggy.py", "fixed.py", "script.py")
    if (directory / script).exists()
)


@pytest.mark.parametrize(
    ("directory", "script"), [corpus_case(*case) for case in CASES]
)
def test_corpus_script_records_completely(
    directory: Path, script: str, corpus_recording: CorpusRecorder
) -> None:
    """Every layer attaches, no hook errors, op counts match, and ops sit on real lines.

    A script that only transpiles (p38) records a transpile in place of a run.
    """
    result = corpus_recording(directory, script)
    run = load_run(Path(run_summary(result.stdout)["run"]))

    assert all(run.coverage.hooks.values()), run.coverage.hooks
    assert run.coverage.missing_targets == []
    assert run.coverage.hook_errors == []
    assert run.coverage.op_count_match and all(run.coverage.op_count_match.values())
    assert run.ops and (run.executions or run.transpiles)
    for op in run.ops:
        assert op.at is not None, op
        source = directory / op.at.file
        assert source.exists(), op.at
        line = source.read_text(encoding="utf-8").splitlines()[op.at.line - 1]
        assert line.strip() and not line.strip().startswith("#"), (op.at, line)
