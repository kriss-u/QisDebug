"""Shared state for the Qiskit hooks: which session they feed and how circuits become programs.

The adapter sets :data:`CONTEXT` when a session starts and clears it when the
session ends. Every patched wrapper checks it first, so a wrapper left behind
by a failed restore does nothing but call the original.
"""

from __future__ import annotations

import inspect
import os
import threading
from dataclasses import dataclass, field
from pathlib import Path
from types import FrameType
from typing import Any

from ...core.config import Config
from ...core.model import Lineage, LineageVia, OpOrigin, ProgramSpec, SourceLoc
from ...core.recorder import OpRecord, Recorder
from ...core.source import SourceLocator
from .. import convert

QISDEBUG_DIR = str(Path(__file__).resolve().parent.parent.parent) + os.sep
_CONTROL_FLOW_DIR = os.sep.join(("qiskit", "circuit", "controlflow")) + os.sep

Site = tuple[SourceLoc, list[SourceLoc]]


def _circuit_length(circuit: Any) -> int:
    return len(circuit.data)


def spec_of(circuit: Any, created_at: SourceLoc | None) -> ProgramSpec:
    """Describe ``circuit`` for :meth:`Recorder.add_program`."""
    qregs, cregs = convert.registers(circuit)
    return ProgramSpec(
        name=getattr(circuit, "name", None),
        num_qubits=int(getattr(circuit, "num_qubits", 0)),
        num_clbits=int(getattr(circuit, "num_clbits", 0)),
        qregs=qregs,
        cregs=cregs,
        created_at=created_at,
    )


@dataclass
class HookContext:
    """What every hook needs from the active session."""

    recorder: Recorder
    locator: SourceLocator
    config: Config
    _lock: threading.RLock = field(default_factory=threading.RLock)

    def site(self, frame: FrameType | None) -> Site | None:
        """Return the user's call site at or above ``frame``, if the call came from user code."""
        return self.locator.call_site(frame)

    def append_site(self, circuit: Any, frame: FrameType | None) -> Site | None:
        """Return the user call site of an append to ``circuit``; None if Qiskit appended it.

        Walking outward from the append, every frame before the user's code
        must be qisdebug's own wrapper, a method of this same circuit or of a
        scope object wrapping it (Qiskit 2.x appends standard gates through
        ``_OuterCircuitScopeInterface``, whose ``.circuit`` is the circuit),
        a method of the circuit this one was copied from (``measure_all(
        inplace=False)`` copies, then measures the copy), or Qiskit's
        control-flow builder. Any other library frame means Qiskit is
        building a circuit for its own use (a gate definition, ``to_gate``,
        ``copy``), which is not the user's construction.
        """
        current = frame
        while current is not None:
            code = current.f_code
            if self.locator.is_user_code(code):
                return self.locator.call_site(current)
            filename = code.co_filename
            if not filename.startswith(QISDEBUG_DIR) and _CONTROL_FLOW_DIR not in filename:
                owner = current.f_locals.get("self")
                if (
                    owner is not circuit
                    and getattr(owner, "circuit", None) is not circuit
                    and not self._copied_from(circuit, owner)
                ):
                    return None
            current = current.f_back
        return None

    def _copied_from(self, circuit: Any, owner: Any) -> bool:
        """Return whether ``circuit`` is a recorded copy of ``owner``."""
        child = convert.program_id_of(circuit)
        parent = convert.program_id_of(owner)
        return (
            child is not None
            and parent is not None
            and self.recorder.parent_of(child, "copy") == parent
        )

    def ensure_program(
        self, circuit: Any, created_at: SourceLoc | None, baseline: int | None = None
    ) -> str:
        """Return the id of ``circuit``'s program, creating it on first sight.

        ``baseline`` is how many instructions the circuit held before qisdebug
        saw it. Hooks that create the program after an append pass the length
        from before that append, so the appended instructions aren't counted
        twice; otherwise the current length is used.
        """
        with self._lock:
            program_id = convert.program_id_of(circuit)
            if program_id is not None and self.recorder.has_program(program_id):
                return program_id
            program_id = self.recorder.add_program(
                spec_of(circuit, created_at),
                _circuit_length(circuit) if baseline is None else baseline,
                circuit,
                _circuit_length,
            )
            convert.tag(circuit, program_id)
            return program_id

    def refresh_width(self, circuit: Any, program_id: str) -> None:
        """Update a program's registers after the user added bits."""
        self.recorder.resize_program(program_id, spec_of(circuit, None))

    def record_instructions(
        self, circuit: Any, program_id: str, start: int, site: Site | None, origin: OpOrigin
    ) -> None:
        """Record ``circuit.data[start:]`` as ops on ``program_id``."""
        data = circuit.data
        at, callers = site if site is not None else (None, [])
        records = []
        for instruction in data[start:]:
            parts = convert.instruction_parts(circuit, instruction)
            if parts is not None:
                records.append(OpRecord(program_id, 0, *parts, at, tuple(callers), origin))
        self.recorder.add_ops(program_id, records)

    def derive(
        self,
        parent: Any,
        child: Any,
        via: LineageVia,
        site: Site | None,
        **details: Any,
    ) -> str:
        """Track ``child`` as a new program derived from ``parent`` and record its ops."""
        at = site[0] if site is not None else None
        parent_id = self.ensure_program(parent, at)
        parent_version = self.recorder.version(parent_id)
        with self._lock:
            child_id = self.recorder.add_program(spec_of(child, at), 0, child, _circuit_length)
            convert.tag(child, child_id)
        self.recorder.add_lineage(
            Lineage(
                child=child_id,
                parent=parent_id,
                parent_version=parent_version,
                via=via,
                at=at,
                **details,
            )
        )
        self.record_instructions(child, child_id, 0, site, "derived")
        return child_id


def wrapper_caller() -> FrameType | None:
    """Return the frame that called the wrapper that called this: the code a hook observes."""
    here = inspect.currentframe()
    wrapper = here.f_back if here is not None else None
    return wrapper.f_back if wrapper is not None else None


CONTEXT: HookContext | None = None
_local = threading.local()


def active() -> HookContext | None:
    """Return the context if recording is on for this thread and no hook is already running."""
    context = CONTEXT
    if context is None or getattr(_local, "depth", 0) > 0 or context.recorder.is_suspended():
        return None
    return context


class Reentry:
    """Marks a hook as running on this thread, so nested patched calls pass straight through."""

    def __enter__(self) -> None:
        _local.depth = getattr(_local, "depth", 0) + 1

    def __exit__(self, *exc_info: object) -> None:
        _local.depth -= 1
