"""G2 acceptance: QisDebug reports exactly the expected findings on every corpus script."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest
from _helpers import run_cli

CORPUS = Path(__file__).resolve().parent.parent / "bench" / "patterns"
CASES = [
    (directory, role)
    for directory in sorted(p for p in CORPUS.iterdir() if p.is_dir())
    for role in ("buggy", "fixed", "script")
    if role in json.loads((directory / "expected.json").read_text(encoding="utf-8"))
]


def _summary(stdout: str) -> dict[str, object]:
    return json.loads(stdout[stdout.index('{\n  "run"') :])


@pytest.mark.parametrize(("directory", "role"), CASES, ids=lambda v: getattr(v, "name", v))
def test_pattern_findings(directory: Path, role: str, tmp_path: Path) -> None:
    """Expected findings appear at their lines, nothing unexpected, required skips reported."""
    expected = json.loads((directory / "expected.json").read_text(encoding="utf-8"))
    if "aer" in expected["requires"] and importlib.util.find_spec("qiskit_aer") is None:
        pytest.skip("needs qiskit-aer")
    spec = expected[role]
    result = run_cli(
        [
            "run",
            "--json",
            "--dir",
            str(tmp_path / "runs"),
            spec["script"],
            *expected.get("argv", []),
        ],
        cwd=directory,
        env=expected.get("env"),
    )
    assert result.returncode == 0, result.stderr
    summary = _summary(result.stdout)
    findings = summary["findings"]
    assert isinstance(findings, list)
    found = [(f["rule"], f["severity"], f["at"]["line"] if f["at"] else None) for f in findings]
    for want in spec["expect"]:
        assert (want["rule"], want["severity"], want["line"]) in found, found
    wanted = {(w["rule"], w["severity"], w["line"]) for w in spec["expect"]}
    unexpected = [
        f for f in found if f not in wanted and f[0] not in spec["allow"] and f[1] == "problem"
    ]
    assert not unexpected, unexpected
    _check_skips(summary, spec.get("require_skips", []))
    for token in expected.get("forbidden_strings", []):
        assert token not in result.stdout and token not in result.stderr


def _check_skips(summary: dict[str, object], required: list[dict[str, str]]) -> None:
    coverage = summary["coverage"]
    assert isinstance(coverage, dict)
    for skip in required:
        status = coverage["checks"][skip["check"]]
        assert status.startswith("skipped") and skip["reason_contains"] in status, status


EXPECTATIONS_PATTERNS = [
    (directory, role)
    for directory, role in CASES
    if "with_expectations" in json.loads((directory / "expected.json").read_text("utf-8"))[role]
]


def _expectations_for(directory: Path, role: str, script: str) -> dict[str, object]:
    """Point each expectation at the line of ``script`` that holds its marker text."""
    data = json.loads((directory / "expectations.json").read_text(encoding="utf-8"))
    lines = (directory / script).read_text(encoding="utf-8").splitlines()
    for expectation in data["expectations"]:
        marker = expectation["at_contains" if role == "buggy" else "fixed_at_contains"]
        number = next(n for n, text in enumerate(lines, 1) if marker in text)
        expectation["at"] = f"{script}:{number}"
    return data


@pytest.mark.parametrize(
    ("directory", "role"), EXPECTATIONS_PATTERNS, ids=lambda v: getattr(v, "name", v)
)
def test_expectations_localize_the_bug(directory: Path, role: str, tmp_path: Path) -> None:
    """``qisdebug check`` names the expected first failing line; the fixed script passes."""
    spec = json.loads((directory / "expected.json").read_text(encoding="utf-8"))[role]
    runs = tmp_path / "runs"
    recorded = run_cli(["run", "--json", "--dir", str(runs), spec["script"]], cwd=directory)
    assert recorded.returncode == 0, recorded.stderr
    run_path = _summary(recorded.stdout)["run"]
    expect_file = tmp_path / "expectations.json"
    expect_file.write_text(
        json.dumps(_expectations_for(directory, role, spec["script"])), encoding="utf-8"
    )
    checked = run_cli(
        ["check", str(run_path), "--expect", str(expect_file), "--json"], cwd=directory
    )
    assert checked.returncode == 0, checked.stderr
    report = json.loads(checked.stdout)
    assert report["first_failing"] == spec["with_expectations"]["first_failing"], report
    assert report["skipped"] == 0, report
