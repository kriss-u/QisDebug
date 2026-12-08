"""Recording what the user's code does to Qiskit objects outside a circuit.

``Operator``, ``Statevector`` and ``SparsePauliOp`` compare exactly with
``==``: two states equal up to a global phase, or one operator with its
terms in another order, are different to it, while ``equiv`` calls them
equal. When a ``==`` (or ``!=``) in the user's code finds them different and
``equiv`` finds them equal, the comparison is recorded.

Writing ``gate.name`` on a standard gate is recorded too. Qiskit keeps a
standard gate by its type, so a copy, a transpile or QPY gives it back its
standard name, and anything that looks it up by the new one misses it
(Qiskit #14387).
"""

from __future__ import annotations

import functools
from collections.abc import Callable
from types import FrameType
from typing import Any

import numpy as np

from ...core import patches
from ...core.model import ComparedKind, ComparisonNote, RenameNote, SourceLoc
from . import HookContext, Reentry, active, wrapper_caller

MAX_DIMENSION = 2**12


def install(
    compared: dict[ComparedKind, Any], instruction_cls: Any, standard: frozenset[type]
) -> tuple[bool, list[str]]:
    """Patch the compared classes' ``__eq__`` and ``Instruction.name``; return if all applied."""
    missing = []
    for kind, cls in compared.items():
        if not patches.patch(cls, "__eq__", _equality_wrapper(kind)):
            missing.append(f"{kind}.__eq__")
    if not patches.patch(instruction_cls, "name", _rename_wrapper(standard)):
        missing.append("Instruction.name")
    return not missing, missing


def _equality_wrapper(kind: ComparedKind) -> Callable[[Callable[..., Any]], Any]:
    def factory(original: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(original)
        def equal(self: Any, other: Any) -> Any:
            context = active()
            if context is None:
                return original(self, other)
            with Reentry():
                result = original(self, other)
            if result is not NotImplemented and not result:
                frame = wrapper_caller()
                _record(context, frame, lambda at: _comparison(kind, at, self, other))
            return result

        return equal

    return factory


def _rename_wrapper(standard: frozenset[type]) -> Callable[[Any], property]:
    def factory(original: Any) -> property:
        def rename(self: Any, value: str) -> None:
            context = active()
            if context is None:
                original.fset(self, value)
                return
            before = original.fget(self)
            original.fset(self, value)
            if getattr(self, "base_class", type(self)) in standard and value != before:
                frame = wrapper_caller()
                _record(context, frame, lambda at: RenameNote(at=at, standard=before, name=value))

        return property(original.fget, rename, original.fdel, original.__doc__)

    return factory


def _phase(left: np.ndarray, right: np.ndarray) -> float:
    """Return the global phase that takes ``right`` to ``left``, read at its largest entry."""
    where = int(np.argmax(np.abs(right)))
    return float(np.angle(left.flat[where] / right.flat[where]))


def _comparison(kind: ComparedKind, at: SourceLoc, left: Any, right: Any) -> ComparisonNote | None:
    """Return the note for a ``==`` that found equivalent ``left`` and ``right`` different."""
    if type(left) is not type(right) or getattr(left, "dim", None) != getattr(right, "dim", None):
        return None
    if kind == "SparsePauliOp":
        return ComparisonNote(kind=kind, at=at, reason="terms") if left.equiv(right) else None
    if np.prod(left.dim) > MAX_DIMENSION or not left.equiv(right):
        return None
    phase = _phase(np.asarray(left.data), np.asarray(right.data))
    return ComparisonNote(kind=kind, at=at, reason="global_phase", phase=phase)


def _record(
    context: HookContext,
    frame: FrameType | None,
    build: Callable[[SourceLoc], ComparisonNote | RenameNote | None],
) -> None:
    """Record the note ``build`` makes if the user's code made the call in ``frame``."""
    try:
        if frame is None or not context.locator.is_user_code(frame.f_code):
            return
        site = context.site(frame)
        if site is None:
            return
        with Reentry():
            note = build(site[0])
        if note is not None:
            context.recorder.observe(note)
    except Exception as error:  # never let recording break the user's comparison or gate
        context.recorder.hook_error("objects", error)
