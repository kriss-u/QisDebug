"""Shared fixtures: each test starts with no session, no QISDEBUG variables, a fresh run dir."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest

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
