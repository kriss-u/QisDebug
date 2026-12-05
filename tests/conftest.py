"""Shared fixtures: each test starts with no session, no QISDEBUG variables, a fresh run dir."""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
from collections.abc import Iterator
from functools import cache
from pathlib import Path

import pytest
from _helpers import CorpusRecorder, record_script, run_pattern

from qisdebug.core import session

pytest_plugins = ["pytester"]

CORPUS_TESTS = {"test_corpus", "test_corpus_recording", "test_parity", "test_pattern_corpus"}
INTERFACE_TESTS = {"test_cli", "test_mcp_tools", "test_measurement_views"}


def pytest_addoption(parser: pytest.Parser) -> None:
    """Allow CI to run an individual suite on its own runner."""
    parser.addoption("--ci-suite", choices=("all", "core", "corpus", "interfaces"), default="all")


def _ci_suite(item: pytest.Item) -> str:
    module = item.path.stem
    if module in CORPUS_TESTS:
        return "corpus"
    if module in INTERFACE_TESTS or module.startswith(("test_gui", "test_tui")):
        return "interfaces"
    return "core"


@pytest.hookimpl(tryfirst=True)
def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Select one Windows suite, keeping full collection for ordinary pytest runs."""
    suite = config.getoption("--ci-suite")
    if suite == "all":
        return
    selected, deselected = [], []
    for item in items:
        if _ci_suite(item) == suite:
            selected.append(item)
        else:
            deselected.append(item)
    items[:] = selected
    config.hook.pytest_deselected(items=deselected)


@pytest.fixture(autouse=True)
def _isolated(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
    """Clear QISDEBUG variables and make sure no session outlives a test."""
    for name in list(os.environ):
        if name.startswith("QISDEBUG"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("QISDEBUG_DIR", str(tmp_path / "runs"))
    monkeypatch.setenv("QISDEBUG_ANALYZE", "off")
    yield
    session.discard()


@pytest.fixture
def run_dir(tmp_path: Path) -> Path:
    """Return the directory sessions in this test write run files to."""
    return tmp_path / "runs"


@pytest.fixture(scope="session")
def corpus_recording(tmp_path_factory: pytest.TempPathFactory) -> CorpusRecorder:
    """Record each corpus script once per worker and share its CLI result."""
    runs = tmp_path_factory.mktemp("corpus-runs")

    @cache
    def record_case(directory: Path, script: str) -> subprocess.CompletedProcess[str]:
        expected = json.loads((directory / "expected.json").read_text(encoding="utf-8"))
        if "aer" in expected.get("requires", []) and importlib.util.find_spec("qiskit_aer") is None:
            pytest.skip("needs qiskit-aer")
        result = run_pattern(directory, script, runs / directory.name / script)
        assert result.returncode == 0, result.stderr
        return result

    return record_case


@pytest.fixture
def multi_file_run(tmp_path: Path) -> Path:
    """Record enough source files to overflow a file tab strip."""
    modules = [f"operation_piece_{index}" for index in range(8)]
    for module in modules:
        (tmp_path / f"{module}.py").write_text("def apply(qc):\n    qc.x(0)\n", encoding="utf-8")
    lines = [
        "from qiskit import QuantumCircuit",
        *(f"import {module}" for module in modules),
        "qc = QuantumCircuit(1)",
        "qc.h(0)",
        *(f"{module}.apply(qc)" for module in modules),
    ]
    (tmp_path / "main.py").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return record_script("main.py", tmp_path, tmp_path / "runs")
