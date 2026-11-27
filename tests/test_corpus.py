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
