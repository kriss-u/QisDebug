"""A minimal non-Qiskit adapter, proving the core runs with no SDK at all."""

from __future__ import annotations

from qisdebug.core.adapter import InstallReport
from qisdebug.core.compat import Bounds
from qisdebug.core.config import Config
from qisdebug.core.model import ProgramSpec, Register
from qisdebug.core.recorder import OpRecord, Recorder
from qisdebug.core.source import SourceLocator


class FakeAdapter:
    """Records one fixed program when installed; patches nothing."""

    name = "fake"
    sdk_package = "fake-sdk"

    def install(self, recorder: Recorder, locator: SourceLocator, config: Config) -> InstallReport:
        """Record one program with one op so the run file is not empty."""
        del locator, config
        spec = ProgramSpec(
            name="fake", num_qubits=1, num_clbits=0, qregs=[Register(name="q", bits=[0])]
        )
        program = recorder.add_program(spec, 0)
        recorder.add_ops(program, [OpRecord(program, 0, "h", (0,), (), (), None, (), "append")])
        return InstallReport(hooks={"fake": True})

    def uninstall(self) -> None:
        """Nothing to remove."""

    def sdk_version(self) -> str | None:
        """Return a fixed version."""
        return "0"

    def extras(self) -> dict[str, str]:
        """Return no extras."""
        return {}

    def bounds(self) -> Bounds:
        """Return no bounds: every check applies."""
        return Bounds({})


def create_adapter() -> FakeAdapter:
    """Return the fake adapter, as the core's adapter loader expects."""
    return FakeAdapter()
