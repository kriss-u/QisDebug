"""pytest --qisdebug: one run file per test, findings in a failing test's report."""

from __future__ import annotations

from pathlib import Path

import pytest

import qisdebug

TESTS = '''
from qiskit import QuantumCircuit
from qiskit.providers.basic_provider import BasicSimulator


def bell():
    sub = QuantumCircuit(2)
    sub.h(0)
    sub.cx(0, 1)
    return sub


def test_bell_counts():
    qc = QuantumCircuit(2, 2)
    qc.compose(bell())
    qc.measure([0, 1], [0, 1])
    counts = BasicSimulator().run(qc, shots=100, seed_simulator=1).result().get_counts()
    assert set(counts) == {"00", "11"}


def test_passes():
    qc = QuantumCircuit(1, 1)
    qc.x(0)
    qc.measure(0, 0)
    BasicSimulator().run(qc, shots=10, seed_simulator=1).result().get_counts()
'''


def test_failing_test_report_lists_run_and_findings(
    pytester: pytest.Pytester, tmp_path: Path
) -> None:
    """Each test gets a run file named after it; the failure shows S1 at its line."""
    pytester.makepyfile(test_circuits=TESTS)
    runs = tmp_path / "plugin-runs"
    result = pytester.runpytest_subprocess(
        "--qisdebug", f"--qisdebug-dir={runs}", "-p", "no:cacheprovider"
    )
    result.assert_outcomes(passed=1, failed=1)
    names = sorted(path.name for path in runs.glob("*.qdrun"))
    assert len(names) == 2
    assert any("test_circuits.py_test_bell_counts" in name for name in names)
    result.stdout.fnmatch_lines(
        [
            "test_circuits.py:17: AssertionError",
            "*- qisdebug -*",
            "run file: *test_bell_counts.qdrun",
            "S1-1 S1 test_circuits.py:14: `compose()` returned a new circuit*",
            "*= qisdebug =*",
            "*test_circuits.py::test_bell_counts: 1 problem(s)*",
        ]
    )
    for path in runs.glob("*.qdrun"):
        assert qisdebug.load_run(path).manifest.analysis.state == "done"


def test_without_the_option_nothing_is_recorded(pytester: pytest.Pytester, tmp_path: Path) -> None:
    """The plugin is inert unless --qisdebug is given."""
    pytester.makepyfile(test_circuits=TESTS)
    runs = tmp_path / "plugin-runs"
    result = pytester.runpytest_subprocess(f"--qisdebug-dir={runs}", "-p", "no:cacheprovider")
    result.assert_outcomes(passed=1, failed=1)
    assert not runs.exists()
    result.stdout.no_fnmatch_line("*- qisdebug -*")
    result.stdout.no_fnmatch_line("*= qisdebug =*")
