"""Checks that the bench/patterns corpus is internally consistent.

These tests need no QisDebug code. They check the corpus itself: every
``expected.json`` parses, every expected line still holds the code it names,
every script runs, buggy and fixed scripts behave differently where the
pattern says they do, and expectations patterns pass and fail where stated.
The checks that QisDebug reports the expected findings come with the
analyzer in stage 2.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Literal

import numpy as np
import pytest
from pydantic import BaseModel, ConfigDict, Field
from qiskit import QuantumCircuit
from qiskit.quantum_info import Statevector

CORPUS = Path(__file__).resolve().parent.parent / "bench" / "patterns"
PATTERN_DIRS = sorted(path for path in CORPUS.iterdir() if path.is_dir())


class ExpectedFinding(BaseModel):
    """One finding a script must produce."""

    model_config = ConfigDict(extra="forbid")

    rule: str
    severity: Literal["problem", "warning"]
    file: str
    line: int = Field(ge=1)
    line_contains: str


class RequiredSkip(BaseModel):
    """A coverage entry that must report a check as skipped."""

    model_config = ConfigDict(extra="forbid")

    check: str
    reason_contains: str


class WithExpectations(BaseModel):
    """How an expectations-group script behaves when given its expectations file."""

    model_config = ConfigDict(extra="forbid")

    file: str
    first_failing: str | None


class ScriptExpectation(BaseModel):
    """What QisDebug must report for one script of a pattern."""

    model_config = ConfigDict(extra="forbid")

    script: str
    expect: list[ExpectedFinding]
    allow: list[str]
    forbid: list[str] = Field(default_factory=list)
    require_skips: list[RequiredSkip] = Field(default_factory=list)
    with_expectations: WithExpectations | None = None


class Pattern(BaseModel):
    """The contents of one ``expected.json``."""

    model_config = ConfigDict(extra="forbid")

    id: str
    title: str
    group: Literal["structure", "pipeline", "results", "expectations"]
    symptom: str
    symptom_kind: Literal["differs", "none"]
    requires: list[str]
    argv: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    forbidden_strings: list[str] = Field(default_factory=list)
    baseline: str | None = None
    buggy: ScriptExpectation | None = None
    fixed: ScriptExpectation | None = None
    script: ScriptExpectation | None = None

    def scripts(self) -> list[ScriptExpectation]:
        """Return every script expectation the pattern defines."""
        return [s for s in (self.buggy, self.fixed, self.script) if s is not None]


class Expectation(BaseModel):
    """One expected state at a source line, as an agent or assertion would supply it."""

    model_config = ConfigDict(extra="forbid")

    at: str
    at_contains: str
    fixed_at_contains: str
    state: dict[str, tuple[float, float]]
    atol: float


class ExpectationsFile(BaseModel):
    """The contents of one ``expectations.json``."""

    model_config = ConfigDict(extra="forbid")

    expectations: list[Expectation]


def load_pattern(directory: Path) -> Pattern:
    """Parse and validate a pattern's ``expected.json``."""
    text = (directory / "expected.json").read_text(encoding="utf-8")
    return Pattern.model_validate_json(text)


def missing_requirements(pattern: Pattern) -> list[str]:
    """Return the extras the pattern needs that are not importable here."""
    modules = {"aer": "qiskit_aer"}
    return [extra for extra in pattern.requires if importlib.util.find_spec(modules[extra]) is None]


def run_script(directory: Path, name: str, pattern: Pattern) -> str:
    """Run one corpus script as ``python <name>`` in its directory and return its stdout."""
    result = subprocess.run(
        [sys.executable, name, *pattern.argv],
        cwd=directory,
        env={**os.environ, **pattern.env},
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, f"{directory.name}/{name} failed:\n{result.stderr}"
    return result.stdout


def line_number(text: str, needle: str) -> int:
    """Return the 1-based number of the only line containing ``needle``."""
    hits = [number for number, line in enumerate(text.splitlines(), 1) if needle in line]
    assert len(hits) == 1, f"{needle!r} found on lines {hits}"
    return hits[0]


def state_after_line(script: Path, upto_line: int) -> Statevector:
    """Run a script's first ``upto_line`` lines; return its ``qc`` state, measurements removed."""
    namespace: dict[str, object] = {}
    sys.path.insert(0, str(script.parent))
    try:
        # Corpus scripts are our own files; this builds the circuit prefix only.
        exec(  # pylint: disable=exec-used
            "\n".join(script.read_text(encoding="utf-8").splitlines()[:upto_line]), namespace
        )
    finally:
        sys.path.remove(str(script.parent))
    circuit = namespace["qc"]
    assert isinstance(circuit, QuantumCircuit)
    unmeasured = circuit.remove_final_measurements(inplace=False)
    assert unmeasured is not None
    return Statevector(unmeasured)


def fidelity(expected: Expectation, actual: Statevector) -> float:
    """Return |<expected|actual>|^2 for a sparse expected state."""
    vector = np.zeros(actual.dim, dtype=complex)
    for label, (real, imag) in expected.state.items():
        vector[int(label, 2)] = complex(real, imag)
    return float(abs(np.vdot(vector, actual.data)) ** 2)


@pytest.mark.parametrize("directory", PATTERN_DIRS, ids=lambda path: path.name)
def test_expected_json_is_consistent(directory: Path) -> None:
    """Every expected finding names a real line, and every file it mentions exists."""
    pattern = load_pattern(directory)
    assert directory.name.startswith(pattern.id)
    assert pattern.scripts()
    for script in pattern.scripts():
        assert (directory / script.script).is_file()
        for finding in script.expect:
            lines = (directory / finding.file).read_text(encoding="utf-8").splitlines()
            assert finding.line_contains in lines[finding.line - 1]
        if script.with_expectations is not None:
            assert pattern.group == "expectations"
            assert (directory / script.with_expectations.file).is_file()
    if pattern.baseline is not None:
        assert (directory / pattern.baseline).is_file()
    # Wrong-but-valid circuits report nothing unless an expectation is
    # supplied, and a baseline run is one.
    if pattern.group == "expectations" and pattern.baseline is None:
        assert all(not script.expect for script in pattern.scripts())


@pytest.mark.parametrize("directory", PATTERN_DIRS, ids=lambda path: path.name)
def test_scripts_run_and_show_their_symptom(directory: Path) -> None:
    """Every script runs, and buggy and fixed outputs differ when the pattern says they do."""
    pattern = load_pattern(directory)
    missing = missing_requirements(pattern)
    if missing:
        pytest.skip(f"needs {', '.join(missing)}")
    outputs = {
        script.script: run_script(directory, script.script, pattern) for script in pattern.scripts()
    }
    if pattern.symptom_kind == "differs":
        assert outputs["buggy.py"] != outputs["fixed.py"]


@pytest.mark.parametrize(
    "directory",
    [path for path in PATTERN_DIRS if (path / "expectations.json").exists()],
    ids=lambda path: path.name,
)
def test_expectations_localize_the_bug(directory: Path) -> None:
    """On buggy.py the first failing expectation is the stated one; on fixed.py all pass."""
    pattern = load_pattern(directory)
    expectations = ExpectationsFile.model_validate_json(
        (directory / "expectations.json").read_text(encoding="utf-8")
    ).expectations
    assert pattern.buggy is not None and pattern.buggy.with_expectations is not None
    buggy = directory / "buggy.py"
    buggy_text = buggy.read_text(encoding="utf-8")
    failing = [
        e.at
        for e in expectations
        if fidelity(e, state_after_line(buggy, line_number(buggy_text, e.at_contains))) < 1 - e.atol
    ]
    assert failing[:1] == [pattern.buggy.with_expectations.first_failing]

    fixed = directory / "fixed.py"
    fixed_text = fixed.read_text(encoding="utf-8")
    for expectation in expectations:
        assert int(expectation.at.rsplit(":", 1)[1]) == line_number(
            buggy_text, expectation.at_contains
        )
        actual = state_after_line(fixed, line_number(fixed_text, expectation.fixed_at_contains))
        assert fidelity(expectation, actual) >= 1 - expectation.atol, expectation.at


def test_secret_pattern_plants_one_token() -> None:
    """The planted s01 token is set in argv and env, and looks like a long hex token."""
    pattern = load_pattern(CORPUS / "s01_secrets")
    (token,) = pattern.forbidden_strings
    assert len(token) >= 64 and all(c in "0123456789abcdef" for c in token)
    assert pattern.argv[-1] == token and pattern.env["QISKIT_IBM_TOKEN"] == token
    assert json.dumps(pattern.model_dump()).count(token) == 3
