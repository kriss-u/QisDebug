"""Recording circuits the user's code writes to a file format that changes them.

``qpy.dump`` does not store that a ``StatePreparation`` is inverted and
loads it back as the forward one (Qiskit #17000). ``qasm3.dumps`` and
``qasm3.dump`` list the parameters of a gate of the user's own by name in its
definition but by position where it is called (Qiskit #17572). Neither
raises or warns.

Whether the installed Qiskit still does this is not read off its version:
each gate at risk is written on its own, and what came out is compared with
what went in. The user's own call runs unchanged. S17 reports the changes.
"""

from __future__ import annotations

import functools
import importlib
import io
import re
import sys
from collections.abc import Callable, Iterator
from typing import Any

from ...core import patches
from ...core.model import ExportChange, ExportFormat, ExportNote
from .. import convert
from . import HookContext, Reentry, active

MAX_GATES = 32
_WRITERS: tuple[tuple[str, str, ExportFormat], ...] = (
    ("qiskit.qpy", "dump", "qpy"),
    ("qiskit.qpy.interface", "dump", "qpy"),
    ("qiskit.qasm3", "dumps", "qasm3"),
    ("qiskit.qasm3", "dump", "qasm3"),
)
_CALL = re.compile(r"^(?P<name>\w+)\((?P<given>.*)\) \w+\[")


def install() -> tuple[bool, list[str]]:
    """Patch the QPY and OpenQASM 3 writers; return whether all applied and which were missing."""
    missing = []
    for module_name, attribute, kind in _WRITERS:
        try:
            module = importlib.import_module(module_name)
        except ImportError:
            missing.append(f"{module_name}.{attribute}")
            continue
        if not patches.patch(module, attribute, _writer_factory(kind)):
            missing.append(f"{module_name}.{attribute}")
    return not missing, missing


def _writer_factory(kind: ExportFormat) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    def factory(original: Callable[..., Any]) -> Callable[..., Any]:
        @functools.wraps(original)
        def write(circuits: Any, *args: Any, **kwargs: Any) -> Any:
            written = original(circuits, *args, **kwargs)
            context = active()
            if context is not None:
                # Fast frame access; inspect.stack() reads every frame's source.
                frame = sys._getframe(1)  # pylint: disable=protected-access
                if context.locator.is_user_code(frame.f_code):
                    try:
                        at = context.locator.location(frame)
                        changes = _changes(context, circuits, kind)
                        context.recorder.observe(ExportNote(at=at, format=kind, changes=changes))
                    except Exception as error:  # never let recording break writing a file
                        context.recorder.hook_error("exports", error)
            return written

        return write

    return factory


def _changes(context: HookContext, circuits: Any, kind: ExportFormat) -> list[ExportChange]:
    """Return the gates in ``circuits`` that ``kind`` does not store as they are."""
    listed = [circuits] if hasattr(circuits, "data") else list(circuits)
    compare = _qpy_change if kind == "qpy" else _qasm3_change
    changes: dict[tuple[str, str], ExportChange] = {}
    with Reentry(), context.recorder.suspended():
        checked: set[tuple[str, str]] = set()
        for operation in (op for circuit in listed for op in _operations(circuit)):
            key = (operation.name, repr(operation.params))
            if key in checked or not _at_risk(operation, kind):
                continue
            checked.add(key)
            change = compare(operation)
            if change is not None:
                changes.setdefault((change.gate, change.written), change)
            if len(checked) >= MAX_GATES:
                break
    return list(changes.values())


def _operations(circuit: Any) -> Iterator[Any]:
    """Yield every operation in ``circuit``, its blocks and the user's own gates' definitions."""
    for instruction in circuit.data:
        operation = instruction.operation
        yield operation
        for block in getattr(operation, "blocks", None) or ():
            yield from _operations(block)
        definition = convert.own_definition(operation)
        if definition is not None:
            yield from _operations(definition)


def _at_risk(operation: Any, kind: ExportFormat) -> bool:
    if kind == "qpy":
        return operation.name == convert.INVERSE_PREPARATION
    return (
        len(operation.params) > 1
        and not getattr(operation, "blocks", None)
        and any(getattr(param, "parameters", None) for param in operation.params)
    )


def _alone(operation: Any) -> Any:
    """Return a circuit holding only ``operation``."""
    from qiskit import QuantumCircuit

    circuit = QuantumCircuit(operation.num_qubits, operation.num_clbits)
    circuit.append(operation, range(operation.num_qubits), range(operation.num_clbits))
    return circuit


def _qpy_change(operation: Any) -> ExportChange | None:
    """Return how ``operation`` changes when it is written as QPY and loaded back."""
    from qiskit import qpy

    stream = io.BytesIO()
    qpy.dump(_alone(operation), stream)
    stream.seek(0)
    loaded = qpy.load(stream)[0].data[0].operation
    if loaded.name == operation.name:
        return None
    return ExportChange(gate=operation.name, given=operation.name, written=loaded.name)


def _qasm3_change(operation: Any) -> ExportChange | None:
    """Return how ``operation``'s parameters are exchanged in OpenQASM 3, if they are.

    Its definition names its parameters after the values it was given, so
    the names in the definition must be those of the call, in that order.
    """
    from qiskit import qasm3

    text = qasm3.dumps(_alone(operation))
    call = _CALL.match(text.strip().splitlines()[-1])
    if call is None:
        return None
    name, given = call["name"], call["given"]
    header = re.search(rf"^gate {re.escape(name)}\((?P<formal>[^)]*)\)", text, re.MULTILINE)
    if header is None:
        return None
    formal = header["formal"]
    names = {p.name for param in operation.params for p in getattr(param, "parameters", ())}
    if formal == given or not set(formal.split(", ")) <= names:
        return None
    return ExportChange(gate=name, given=f"{name}({given})", written=f"gate {name}({formal})")
