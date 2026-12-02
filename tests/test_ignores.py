"""``# qisdebug: ignore`` comments: parsing them, and silencing findings on their lines."""

from __future__ import annotations

import runpy
from pathlib import Path

from _helpers import record_and_analyze

from qisdebug.cli import render
from qisdebug.core import query
from qisdebug.core.ignores import parse, scan, silenced
from qisdebug.core.model import Finding, IgnoreComment, Run, SourceLoc

GATE_AFTER_MEASURE = """\
from qiskit import QuantumCircuit
from qiskit.providers.basic_provider import BasicSimulator

bell = QuantumCircuit(2, 2)
bell.h(0)
bell.cx(0, 1)
bell.measure([0, 1], [0, 1])
bell.x(1){comment}
BasicSimulator().run(bell, shots=10, seed_simulator=1).result().get_counts()
"""


def _finding(rule: str, line: int) -> Finding:
    return Finding(
        id="",
        rule=rule,
        severity="warning",
        group="structure",
        message="",
        at=SourceLoc(file="a.py", line=line, function="<module>"),
    )


def test_parse_reads_rule_lists_and_the_bare_form() -> None:
    """Ids are upper-cased and deduplicated; a bracket with no valid id silences nothing."""
    assert parse("# qisdebug: ignore") == []
    assert parse("#qisdebug:ignore[s10, C1, S10]") == ["C1", "S10"]
    assert parse("# qisdebug: ignore[typo, c1 ]") == ["C1"]
    assert parse("# qisdebug: ignore[typo]") is None
    assert parse("# qisdebug: ignored") is None
    assert parse("# noqa  # qisdebug: ignore[S3]") == ["S3"]
    assert parse("# a plain comment") is None


def test_scan_covers_the_whole_statement() -> None:
    """A comment covers every line of its statement; strings and lone comment lines don't count."""
    source = b"""\
qc.h(0)  # qisdebug: ignore[S10]
qc.append(
    gate,  # qisdebug: ignore
    [0],
)
# qisdebug: ignore[S1]
text = "# qisdebug: ignore"
qc.x(0)
"""
    assert scan(source, "a.py") == [
        IgnoreComment(file="a.py", first=1, last=1, rules=["S10"]),
        IgnoreComment(file="a.py", first=2, last=5, rules=[]),
    ]


def test_scan_keeps_what_it_found_before_a_tokenize_error() -> None:
    """A file that stops tokenizing (an unclosed bracket) keeps the earlier comments."""
    source = b"qc.h(0)  # qisdebug: ignore[S3]\nqc.x(\n"
    assert scan(source, "a.py") == [IgnoreComment(file="a.py", first=1, last=1, rules=["S3"])]


def test_silenced_matches_file_line_and_rule() -> None:
    """Only a comment on the finding's line, naming its rule or none, silences it."""
    comments = [
        IgnoreComment(file="a.py", first=3, last=5, rules=["S3"]),
        IgnoreComment(file="a.py", first=9, last=9),
    ]
    assert silenced(_finding("S3", 4), comments)
    assert not silenced(_finding("S4", 4), comments)
    assert not silenced(_finding("S3", 6), comments)
    assert silenced(_finding("C1", 9), comments)
    assert not silenced(_finding("S3", 4).model_copy(update={"at": None}), comments)


def _analysed(tmp_path: Path, comment: str) -> Run:
    script = tmp_path / "script.py"
    script.write_text(GATE_AFTER_MEASURE.format(comment=comment), encoding="utf-8")
    return record_and_analyze(lambda: runpy.run_path(str(script)))


def test_without_a_comment_the_finding_shows(tmp_path: Path) -> None:
    """The script fires S3 at the gate after the measurement, and nothing is ignored."""
    run = _analysed(tmp_path, "")
    assert [(f.rule, f.at.line if f.at else 0) for f in run.findings] == [("S3", 8)]
    assert run.ignored == [] and run.coverage.checks["S3"] == "warning"


def test_a_comment_naming_the_rule_moves_the_finding_to_ignored(tmp_path: Path) -> None:
    """The finding leaves the findings, and coverage and every verdict count it as ignored."""
    run = _analysed(tmp_path, "  # qisdebug: ignore[S3]")
    assert [f.rule for f in run.findings if f.rule == "S3"] == []
    assert [(f.rule, f.id) for f in run.ignored] == [("S3", f"S3-{len(run.findings) + 1}")]
    assert run.coverage.checks["S3"] == "ok: 1 measured circuit checked (1 ignored)"
    assert query.finding_by_id(run, run.ignored[0].id) == run.ignored[0]
    assert "1 ignored by a comment" in render.verdict(run, Path("run.qdrun"))


def test_a_comment_naming_another_rule_silences_nothing(tmp_path: Path) -> None:
    """``ignore[S4]`` on the line leaves its S3 finding in place."""
    run = _analysed(tmp_path, "  # qisdebug: ignore[S4]")
    assert [f.rule for f in run.findings] == ["S3"] and run.ignored == []
