"""Recording operators that may not be the ones the user's code meant.

``Pauli((z, x, phase))`` stores whatever ``phase`` it is given: an array
keeps all its values but only the first is ever read, and a float keeps its
fraction, which the label and Pauli products drop while the matrix uses
it. ``pauli[qubits]`` returns the selected qubits without the phase. Only
calls made directly from the user's code are recorded, and only when there
is a phase to lose; S13 decides what to report.

``SparsePauliOp.assign_parameters`` pairs a list of values with its
parameters in the order of a set, which changes from run to run (Qiskit
#17823). Each list given is recorded with whether this Qiskit fixes the
order, which is asked of Qiskit itself rather than read off its version.
"""

from __future__ import annotations

import functools
from collections.abc import Callable, Sequence
from types import FrameType
from typing import Any

import numpy as np

from ...core import patches
from ...core.model import OperatorBinding, PauliNote, SourceLoc
from . import HookContext, Reentry, active, wrapper_caller

MAX_LABEL = 64
MAX_GIVEN = 8
PROBE_SIZE = 12


def install(pauli_cls: Any, sparse_cls: Any) -> tuple[bool, list[str]]:
    """Patch ``Pauli`` and ``SparsePauliOp.assign_parameters``; return whether all applied."""
    missing = []
    if not patches.patch(pauli_cls, "__init__", _init_wrapper):
        missing.append("Pauli.__init__")
    if not patches.patch(pauli_cls, "__getitem__", _select_wrapper):
        missing.append("Pauli.__getitem__")
    if not patches.patch(sparse_cls, "assign_parameters", _assign_wrapper):
        missing.append("SparsePauliOp.assign_parameters")
    return not missing, missing


def _init_wrapper(original: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(original)
    def init(self: Any, *args: Any, **kwargs: Any) -> None:
        context = active()
        if context is None:
            original(self, *args, **kwargs)
            return
        with Reentry():
            original(self, *args, **kwargs)
        given = _odd_phase(args[0] if args else kwargs.get("data"))
        if given is not None:
            _record(context, wrapper_caller(), lambda at: _phase_note(at, self, given))

    return init


def _select_wrapper(original: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(original)
    def select(self: Any, qubits: Any) -> Any:
        context = active()
        if context is None:
            return original(self, qubits)
        with Reentry():
            selected = original(self, qubits)
        if np.any(np.asarray(self.phase) != 0):
            _record(context, wrapper_caller(), lambda at: _selection_note(at, self, selected))
        return selected

    return select


def _assign_wrapper(original: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(original)
    def assign_parameters(self: Any, parameters: Any, *args: Any, **kwargs: Any) -> Any:
        context = active()
        if context is None or not isinstance(parameters, Sequence):
            return original(self, parameters, *args, **kwargs)
        with Reentry():
            order = [str(parameter.name) for parameter in self.parameters]
            bound = original(self, parameters, *args, **kwargs)
        _record(
            context,
            wrapper_caller(),
            lambda at: OperatorBinding(
                at=at, order=order, fixed_order=len(order) < 2 or _orders_parameters(type(self))
            ),
        )
        return bound

    return assign_parameters


@functools.cache
def _orders_parameters(sparse_cls: Any) -> bool:
    """Return whether this Qiskit lists an operator's parameters in name order.

    Asked once, of an operator with enough parameters that an unordered set
    does not come out sorted by chance (1 in 12!).
    """
    from qiskit.circuit import Parameter

    names = [f"p{index:02}" for index in range(PROBE_SIZE)]
    with Reentry():
        probe = sparse_cls(["X"] * PROBE_SIZE, [1 * Parameter(name) for name in names])
        return [parameter.name for parameter in probe.parameters] == names


def _odd_phase(data: Any) -> np.ndarray | None:
    """Return the phase of a ``(z, x, phase)`` tuple when it is not a single integer."""
    if not isinstance(data, tuple) or len(data) != 3:
        return None
    phase = data[2]
    if isinstance(phase, (int, np.integer, np.bool_)):
        return None
    return np.asarray(phase).ravel()


def _label(pauli: Any) -> str:
    label = str(pauli.to_label())
    return label if len(label) <= MAX_LABEL else label[:MAX_LABEL] + "..."


def _phase_note(at: SourceLoc, pauli: Any, given: np.ndarray) -> PauliNote:
    """Describe a Pauli built from ``(z, x, given)``."""
    values = [float(value) for value in np.real(given[:MAX_GIVEN])]
    return PauliNote(kind="phase", at=at, label=_label(pauli), given=values, size=int(given.size))


def _selection_note(at: SourceLoc, source: Any, selected: Any) -> PauliNote:
    """Describe the Pauli ``selected`` from some qubits of ``source``."""
    return PauliNote(kind="selection", at=at, label=_label(selected), source=_label(source))


def _record(
    context: HookContext,
    frame: FrameType | None,
    build: Callable[[SourceLoc], PauliNote | OperatorBinding],
) -> None:
    """Record the note ``build`` makes if the user's code made the call in ``frame``."""
    try:
        if frame is None or not context.locator.is_user_code(frame.f_code):
            return
        site = context.site(frame)
        if site is not None:
            context.recorder.observe(build(site[0]))
    except Exception as error:  # never let recording break the user's operator code
        context.recorder.hook_error("operators", error)
