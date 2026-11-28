"""The core records and writes a run with a fake adapter while every qiskit import fails."""

from __future__ import annotations

import os
import textwrap
from pathlib import Path

from _helpers import clean_environment, run_python

CHILD = textwrap.dedent(
    """
    import sys

    class BlockQiskit:
        def find_spec(self, name, path=None, target=None):
            if name == "qiskit" or name.startswith(("qiskit.", "qiskit_")):
                raise ImportError(f"qiskit is blocked in this test: {name}")
            return None

    sys.meta_path.insert(0, BlockQiskit())

    from qisdebug.core import assertions, query, runfile, session, viewer
    from qisdebug.mcp import tools
    session.start(origin=session.Origin(adapter_module="fake_adapter"), run_dir=sys.argv[1])
    path = session.end()
    run = runfile.read(path)
    assert [op.name for op in run.ops] == ["h"], run.ops
    assert run.manifest.sdk == "fake"
    assert viewer.overview(path).programs, "the overview reads a run without the SDK"
    assert not [m for m in sys.modules if m == "qiskit" or m.startswith("qiskit.")]
    print("core-ok")
    """
)


def test_core_needs_no_sdk(tmp_path: Path) -> None:
    """Importing and using qisdebug.core never imports qiskit."""
    pythonpath = os.pathsep.join([str(Path(__file__).parent), os.environ.get("PYTHONPATH", "")])
    result = run_python(CHILD, clean_environment(PYTHONPATH=pythonpath), str(tmp_path / "runs"))
    assert result.returncode == 0, result.stderr
    assert "core-ok" in result.stdout
