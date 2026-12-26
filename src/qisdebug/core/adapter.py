"""The contract between the SDK-neutral core and an SDK adapter.

The core never imports an SDK. It loads an adapter by module name
(:func:`load_adapter`) and talks to it only through :class:`Adapter`. Qiskit
is the first adapter (``qisdebug.qiskit``); a Cirq adapter would implement the
same protocol.

Circuits cross the boundary only as base64 bytes in the SDK's own format
(QPY for Qiskit) or as recorded :class:`~.model.Op` lists; states come back
as numpy arrays, so the core never sees an SDK object it would have to
understand.
"""

from __future__ import annotations

import importlib
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, NamedTuple, Protocol

import numpy as np
from numpy.typing import NDArray
from pydantic import BaseModel, Field

from .budget import Budget
from .compat import Bounds
from .config import Config
from .model import Op, SourceLoc
from .recorder import Recorder
from .source import SourceLocator

if TYPE_CHECKING:
    from .checks import CheckContext, CheckResult

DEFAULT_ADAPTER = "qisdebug.qiskit"


class Skip(BaseModel):
    """Why a computation was not done (too large, dynamic circuit, unsupported input)."""

    reason: str


Amplitudes = NDArray[np.complex128]


class Evolved(NamedTuple):
    """A state reached by :meth:`Adapter.evolve`: after ``reached`` instructions."""

    reached: int
    amplitudes: Amplitudes


class ConditionalBranch(NamedTuple):
    """One ideal classical outcome and its normalized amplitudes on remaining qubits."""

    bits: str
    probability: float
    amplitudes: Amplitudes


class PartialMeasurement(NamedTuple):
    """Ideal states of the unmeasured wires conditioned on a classical outcome."""

    qubits: list[int]
    branches: list[ConditionalBranch]
    omitted: int


class Instruction(BaseModel):
    """One instruction read back from a recorded circuit's bytes (no source line)."""

    name: str
    qubits: list[int]
    clbits: list[int] = Field(default_factory=list)
    params: list[float | str] = Field(default_factory=list)


class Tracked(BaseModel):
    """A live circuit as an assertion saw it: its program, length and bytes."""

    program: str
    length: int
    circuit_b64: str | None = None


class InstallReport(BaseModel):
    """Which hook layers an adapter attached, and which patch targets were missing."""

    hooks: dict[str, bool] = Field(default_factory=dict)
    missing: list[str] = Field(default_factory=list)


class Recording(Protocol):
    """What an adapter does in the user's process, with live circuits."""

    def install(self, recorder: Recorder, locator: SourceLocator, config: Config) -> InstallReport:
        """Install the SDK's hooks so they feed ``recorder``."""
        raise NotImplementedError

    def uninstall(self) -> None:
        """Remove the SDK's hooks; patches themselves are restored by :mod:`.patches`."""
        raise NotImplementedError

    def sdk_version(self) -> str | None:
        """Return the installed SDK version, if known."""
        raise NotImplementedError

    def extras(self) -> dict[str, str]:
        """Return versions of optional SDK packages present (for example a simulator)."""
        raise NotImplementedError

    def track(self, circuit: object, at: SourceLoc | None) -> Tracked | None:
        """Return the program behind a live circuit, its length and bytes; None if not a circuit."""
        raise NotImplementedError

    def serialize(self, circuit: object) -> str | None:
        """Return a live circuit as base64 bytes, or None if it cannot be serialized."""
        raise NotImplementedError


class Adapter(Recording, Protocol):
    """What the core needs from an SDK adapter.

    ``sdk_package`` is the distribution whose version ``sdk_version``
    reports, the name a bound on the SDK uses.
    """

    name: str
    sdk_package: str

    def bounds(self) -> Bounds:
        """Return the package versions each bounded check works on, for this SDK."""
        raise NotImplementedError

    def exact_distribution(
        self, circuit_b64: str, parameter_values: list[list[float]] | None, budget: Budget
    ) -> dict[str, float] | Skip:
        """Return the exact outcome distribution of a circuit, keyed as the SDK's counts are."""
        raise NotImplementedError

    def bound_as(self, circuit_b64: str, values: dict[str, float], ran_b64: str) -> str | Skip:
        """Return a transpile's input with the parameters bound since its transpile bound too.

        ``ran_b64`` is the circuit that ran: a parameter still free in it
        stays free. One it lacks and ``values`` does not name was dropped by
        the transpiler, so no value of it matters, and it gets a fixed one.
        """
        raise NotImplementedError

    def checks(self) -> list[tuple[str, Callable[[CheckContext], CheckResult]]]:
        """Return the SDK-specific checks, as ``(rule id, check)`` pairs."""
        raise NotImplementedError

    def load_circuit_file(self, path: Path) -> str:
        """Read a circuit file (QPY or OpenQASM) and return it as base64 bytes."""
        raise NotImplementedError

    def circuit_length(self, circuit_b64: str) -> int | Skip:
        """Return how many instructions a recorded circuit holds."""
        raise NotImplementedError

    def prefix_state(self, circuit_b64: str, upto: int | None, budget: Budget) -> Amplitudes | Skip:
        """Return the state after the first ``upto`` instructions (all if None), qubit 0 lowest."""
        raise NotImplementedError

    def evolve(
        self,
        circuit_b64: str,
        start: tuple[int, Amplitudes] | None,
        upto: int,
        budget: Budget,
        still_wanted: Callable[[], bool],
    ) -> Evolved | Skip:
        """Return the state after ``upto`` instructions, reached from a known state.

        ``start`` is a state already computed and how many instructions it
        is after (None: start from all zeros). The adapter applies the
        instructions in between, or their inverses to go back, so stepping
        costs one instruction instead of the whole prefix. It asks
        ``still_wanted`` between instructions and, once that is false, stops
        and returns the state it got to, which the caller can keep.
        """
        raise NotImplementedError

    def prefix_distribution(
        self, circuit_b64: str, upto: int | None, budget: Budget
    ) -> dict[str, float] | Skip:
        """Return the outcome distribution after ``upto`` instructions.

        Keyed like the SDK's counts when the prefix measures, otherwise by
        basis state over all qubits.
        """
        raise NotImplementedError

    def partial_measurement(
        self, circuit_b64: str, upto: int, budget: Budget, top_k: int
    ) -> PartialMeasurement | Skip | None:
        """Return the ideal conditional states, or None when this prefix has no partial readout."""
        raise NotImplementedError

    def equivalent(
        self, a_b64: str, b_b64: str, budget: Budget, upto: int | None = None
    ) -> bool | Skip:
        """Return whether ``a`` (its first ``upto`` instructions) and ``b`` agree up to phase."""
        raise NotImplementedError

    def rebuild(self, ops: list[Op], num_qubits: int, num_clbits: int) -> str | Skip:
        """Rebuild a circuit from recorded ops (standard gates only) as base64 bytes."""
        raise NotImplementedError

    def draw(
        self, circuit_b64: str, upto: int | None, dark: bool, start: int = 0, paste: bool = False
    ) -> bytes | Skip:
        """Return the SDK's own drawing of instructions ``start`` to ``upto`` as PNG bytes.

        ``paste`` asks for a picture to paste elsewhere: on an opaque white
        background, wrapped into rows, at a higher resolution.
        """
        raise NotImplementedError

    def instructions(self, circuit_b64: str) -> list[Instruction] | Skip:
        """Return a recorded circuit's instructions, for circuits whose ops were not recorded.

        A transpiler builds its output inside the SDK, where recording is off,
        so only the output's bytes exist; this reads its instructions back.
        """
        raise NotImplementedError

    def draw_text(self, circuit_b64: str, upto: int | None) -> str | Skip:
        """Return the SDK's own text drawing of the first ``upto`` instructions, unfolded."""
        raise NotImplementedError


def load_adapter(module_name: str = DEFAULT_ADAPTER) -> Adapter:
    """Import ``module_name`` and return the adapter its ``create_adapter()`` builds."""
    module = importlib.import_module(module_name)
    adapter: Adapter = module.create_adapter()
    return adapter
