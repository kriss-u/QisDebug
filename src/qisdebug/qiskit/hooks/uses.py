"""Recording circuits the user's code hands to ``qiskit.quantum_info`` and the like.

``Statevector(qc)``, ``DensityMatrix(qc)``, ``Operator(qc)``, their
``from_instruction``/``from_circuit`` and ``evolve(qc)`` all turn the
circuit into an instruction with ``QuantumCircuit.to_instruction``, and
``qc.to_gate()`` is a use in its own right, so wrapping those two (and
``Clifford.__init__``, which reads the circuit directly) sees every such
use. A use is recorded only for a circuit qisdebug already follows and only
when the call came from user code; S1 then does not call the circuit unused.
"""

from __future__ import annotations

import functools
import inspect
from collections.abc import Callable
from types import FrameType
from typing import Any

from ...core import patches
from ...core.model import Use
from .. import convert
from . import QISDEBUG_DIR, HookContext, Reentry, active


def install(circuit_cls: Any, clifford_cls: Any) -> tuple[bool, list[str]]:
    """Patch the circuit conversions and ``Clifford.__init__``; return whether all applied."""
    missing = []
    for attribute in ("to_instruction", "to_gate"):
        if not patches.patch(circuit_cls, attribute, _converting_wrapper):
            missing.append(f"QuantumCircuit.{attribute}")
    if not patches.patch(clifford_cls, "__init__", _clifford_wrapper):
        missing.append("Clifford.__init__")
    return not missing, missing


def _converting_wrapper(original: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(original)
    def converting(self: Any, *args: Any, **kwargs: Any) -> Any:
        context = active()
        if context is None:
            return original(self, *args, **kwargs)
        _record(context, self, _caller(), original.__name__)
        with Reentry():
            return original(self, *args, **kwargs)

    return converting


def _clifford_wrapper(original: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(original)
    def init(self: Any, data: Any, *args: Any, **kwargs: Any) -> None:
        context = active()
        if context is None:
            original(self, data, *args, **kwargs)
            return
        _record(context, data, _caller(), "Clifford")
        with Reentry():
            original(self, data, *args, **kwargs)

    return init


def _caller() -> FrameType | None:
    """Return the frame that called the wrapper that called this."""
    here = inspect.currentframe()
    wrapper = here.f_back if here is not None else None
    return wrapper.f_back if wrapper is not None else None


def _record(context: HookContext, circuit: Any, frame: FrameType | None, default: str) -> None:
    """Record a use of ``circuit`` if qisdebug follows it and the user's code made the call."""
    program_id = convert.program_id_of(circuit)
    if program_id is None or not context.recorder.has_program(program_id):
        return
    site = context.site(frame)
    if site is None:
        return
    record = Use(
        program=program_id,
        version=context.recorder.version(program_id),
        via=_called(context, frame, default),
        at=site[0],
    )
    context.recorder.observe(record)


def _called(context: HookContext, frame: FrameType | None, default: str) -> str:
    """Return what the user's code called: the library frame just below it (``Statevector``)."""
    below = None
    while frame is not None and not context.locator.is_user_code(frame.f_code):
        if not frame.f_code.co_filename.startswith(QISDEBUG_DIR):
            below = frame
        frame = frame.f_back
    if below is None:
        return default
    name = getattr(below.f_code, "co_qualname", below.f_code.co_name)
    return name.removesuffix(".__init__")
