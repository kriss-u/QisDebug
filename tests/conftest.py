"""Shared fixtures: each test starts with no session, no QISDEBUG variables, a fresh run dir."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from _helpers import record_script

from qisdebug.core import session

pytest_plugins = ["pytester"]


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
