"""Checks on the package shell that stays while the 1.0 rewrite is built."""

from __future__ import annotations

import subprocess
import sys


def test_version_is_exposed() -> None:
    """The package exposes a version string for semantic-release to stamp."""
    import qisdebug

    assert isinstance(qisdebug.__version__, str)
    assert qisdebug.__version__


def test_import_has_no_qiskit_side_effects() -> None:
    """Importing qisdebug imports no Qiskit module, so it patches nothing."""
    code = "import sys, qisdebug; print(any(m.startswith('qiskit') for m in sys.modules))"
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )
    assert result.stdout.strip() == "False"
