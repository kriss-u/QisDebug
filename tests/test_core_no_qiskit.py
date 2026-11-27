"""The core records and writes a run with a fake adapter while every qiskit import fails."""

from __future__ import annotations

import os
import subprocess
import sys
import textwrap
from pathlib import Path

CHILD = textwrap.dedent(
    """
    import sys

    class BlockQiskit:
        def find_spec(self, name, path=None, target=None):
            if name == "qiskit" or name.startswith(("qiskit.", "qiskit_")):
                raise ImportError(f"qiskit is blocked in this test: {name}")
            return None

    sys.meta_path.insert(0, BlockQiskit())

    from qisdebug.core import runfile, session
    session.start(adapter="fake_adapter", run_dir=sys.argv[1])
    path = session.end()
    run = runfile.read(path)
    assert [op.name for op in run.ops] == ["h"], run.ops
    assert run.manifest.sdk == "fake"
    assert not [m for m in sys.modules if m == "qiskit" or m.startswith("qiskit.")]
    print("core-ok")
    """
)


def test_core_needs_no_sdk(tmp_path: Path) -> None:
    """Importing and using qisdebug.core never imports qiskit."""
    environment = {k: v for k, v in os.environ.items() if not k.startswith("QISDEBUG")}
    environment["PYTHONPATH"] = os.pathsep.join(
        [str(Path(__file__).parent), environment.get("PYTHONPATH", "")]
    )
    result = subprocess.run(
        [sys.executable, "-c", CHILD, str(tmp_path / "runs")],
        env=environment,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "core-ok" in result.stdout
