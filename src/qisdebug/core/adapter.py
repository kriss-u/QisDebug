"""The contract between the SDK-neutral core and an SDK adapter.

The core never imports an SDK. It loads an adapter by module name
(:func:`load_adapter`) and talks to it only through :class:`Adapter`. Qiskit
is the first adapter (``qisdebug.qiskit``); a Cirq adapter would implement the
same protocol. Analysis methods (shadow simulation, equivalence) join this
protocol in stage 2.
"""

from __future__ import annotations

import importlib
from typing import Protocol

from pydantic import BaseModel, Field

from .config import Config
from .recorder import Recorder
from .source import SourceLocator

DEFAULT_ADAPTER = "qisdebug.qiskit"


class InstallReport(BaseModel):
    """Which hook layers an adapter attached, and which patch targets were missing."""

    hooks: dict[str, bool] = Field(default_factory=dict)
    missing: list[str] = Field(default_factory=list)


class Adapter(Protocol):
    """What the core needs from an SDK adapter."""

    name: str

    def install(self, recorder: Recorder, locator: SourceLocator, config: Config) -> InstallReport:
        """Install the SDK's hooks so they feed ``recorder``."""
        ...

    def uninstall(self) -> None:
        """Remove the SDK's hooks; patches themselves are restored by :mod:`.patches`."""
        ...

    def sdk_version(self) -> str | None:
        """Return the installed SDK version, if known."""
        ...

    def extras(self) -> dict[str, str]:
        """Return versions of optional SDK packages present (for example a simulator)."""
        ...


def load_adapter(module_name: str = DEFAULT_ADAPTER) -> Adapter:
    """Import ``module_name`` and return the adapter its ``create_adapter()`` builds."""
    module = importlib.import_module(module_name)
    adapter: Adapter = module.create_adapter()
    return adapter
