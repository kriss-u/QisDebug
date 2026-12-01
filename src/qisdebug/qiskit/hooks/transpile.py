"""Recording transpilation: one record per circuit per pass-manager run.

``PassManager.run`` is where ``qiskit.transpile`` and hand-built pass managers
meet, so it is the patch point. Per-pass detail comes from Qiskit's own
``callback`` argument, the supported extension point, and is collected only
for single-circuit runs: batched runs may fan out to worker processes, where
a callback can't report back.

Each output becomes a new program linked to the input by a ``transpile``
lineage edge that names the input's version, so later gates added to the
input are distinguishable from what was transpiled. The target is taken from
``transpile()``'s own arguments when the run came from there, and otherwise
from the arguments of the ``generate_preset_pass_manager`` call that built
the pass manager, which the wrapper below tags it with.
"""

from __future__ import annotations

import functools
import importlib
import inspect
import sys
import time
from collections.abc import Callable, Mapping
from types import FrameType
from typing import Any

from ...core import patches
from ...core.model import Lineage, Pass, Target, Transpile
from ...core.recorder import new_id
from .. import convert
from . import HookContext, Reentry, active, spec_of

_TRANSPILE_FILE = "transpiler.py"


_PRESET = "generate_preset_pass_manager"
_PRESET_TAG = "_qisdebug_target"
# Every namespace that holds its own reference to the function: patching one
# does not change what ``from <module> import generate_preset_pass_manager``
# gives in another.
_PRESET_MODULES = (
    "qiskit",
    "qiskit.transpiler",
    "qiskit.transpiler.preset_passmanagers",
    "qiskit.transpiler.preset_passmanagers.generate_preset_pass_manager",
    "qiskit.compiler.transpiler",
)


def install(pass_manager_cls: Any) -> tuple[bool, list[str]]:
    """Patch ``PassManager.run`` and ``generate_preset_pass_manager``.

    Return whether ``run`` was patched and which targets were missing.
    """
    missing: list[str] = []
    applied = patches.patch(pass_manager_cls, "run", _run_wrapper)
    if not applied:
        missing.append("PassManager.run")
    tagged = False
    for name in _PRESET_MODULES:
        try:
            module = importlib.import_module(name)
        except ImportError:
            continue
        if getattr(module, _PRESET, None) is not None:
            tagged = patches.patch(module, _PRESET, _preset_wrapper) or tagged
    if not tagged:
        missing.append(_PRESET)
    return applied, missing


def _preset_wrapper(original: Callable[..., Any]) -> Callable[..., Any]:
    """Tag each pass manager it returns with the target it was built for."""
    signature = inspect.signature(original)

    @functools.wraps(original)
    def generate(*args: Any, **kwargs: Any) -> Any:
        manager = original(*args, **kwargs)
        context = active()
        if context is None:
            return manager
        try:
            target = _target_from_arguments(signature.bind_partial(*args, **kwargs).arguments)
            if target is not None:
                setattr(manager, _PRESET_TAG, target)
        except Exception as error:  # never let recording break the user's pass manager
            context.recorder.hook_error("transpile", error)
        return manager

    return generate


def _preset_target(manager: Any) -> Target | None:
    """Return the target ``generate_preset_pass_manager`` tagged ``manager`` with, if any."""
    target = getattr(manager, _PRESET_TAG, None)
    return target if isinstance(target, Target) else None


def _run_wrapper(original: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(original)
    def run(
        self: Any,
        circuits: Any,
        output_name: Any = None,
        callback: Any = None,
        num_processes: Any = None,
        **kwargs: Any,
    ) -> Any:
        context = active()
        if context is None:
            return original(self, circuits, output_name, callback, num_processes, **kwargs)
        # Fast frame access; inspect.stack() reads every frame's source.
        frame = sys._getframe(1)  # pylint: disable=protected-access
        site = context.site(frame)
        items = _circuit_list(circuits)
        if site is None or items is None:
            return original(self, circuits, output_name, callback, num_processes, **kwargs)

        with Reentry():
            records = _start_records(
                context,
                items,
                site,
                _target_from_frames(frame) or _preset_target(self),
                len(items) > 1,
            )
            chained = (
                _chained_callback(context, records[0], callback) if len(items) == 1 else callback
            )
            started = time.perf_counter()
            with context.recorder.suspended():
                result = original(self, circuits, output_name, chained, num_processes, **kwargs)
            try:
                _finish_records(
                    context,
                    records,
                    list(result) if isinstance(result, list) else [result],
                    site,
                    time.perf_counter() - started,
                )
            except Exception as error:  # never let recording break the user's transpile call
                context.recorder.hook_error("transpile", error)
        return result

    return run


def _circuit_list(circuits: Any) -> list[Any] | None:
    if hasattr(circuits, "data") and hasattr(circuits, "num_qubits"):
        return [circuits]
    if (
        isinstance(circuits, (list, tuple))
        and circuits
        and all(hasattr(c, "data") for c in circuits)
    ):
        return list(circuits)
    return None


def _start_records(
    context: HookContext, items: list[Any], site: Any, target: Target | None, batched: bool
) -> list[Transpile]:
    records = []
    for circuit in items:
        program_id = context.ensure_program(circuit, site[0])
        with context.recorder.suspended():
            input_b64 = convert.qpy_b64(circuit)
        records.append(
            context.recorder.add_transpile(
                Transpile(
                    id=new_id(),
                    input=program_id,
                    input_version=context.recorder.version(program_id),
                    at=site[0],
                    target=target,
                    batched=batched,
                    input_b64=input_b64,
                )
            )
        )
    return records


def _finish_records(
    context: HookContext,
    records: list[Transpile],
    outputs: list[Any],
    site: Any,
    duration: float,
) -> None:
    for record, output in zip(records, outputs):
        with context.recorder.suspended():
            output_b64 = convert.qpy_b64(output)
        output_id = context.recorder.add_program(
            spec_of(output, site[0]), len(output.data), output, lambda circuit: len(circuit.data)
        )
        convert.tag(output, output_id)
        record.output = output_id
        record.duration = duration
        record.layout = convert.layout_of(output)
        record.output_b64 = output_b64
        context.recorder.add_lineage(
            Lineage(
                child=output_id,
                parent=record.input,
                parent_version=record.input_version,
                via="transpile",
                at=site[0],
            )
        )


def _target_from_frames(frame: FrameType | None) -> Target | None:
    """Read the target from the arguments of an enclosing ``qiskit.transpile`` call, if any."""
    current = frame
    while current is not None:
        code = current.f_code
        if code.co_name == "transpile" and code.co_filename.endswith(_TRANSPILE_FILE):
            return _target_from_arguments(current.f_locals)
        current = current.f_back
    return None


def _target_from_arguments(arguments: Mapping[str, Any]) -> Target | None:
    """Describe the target a transpile was asked for: ``target``, else ``backend``, else bases."""
    target = arguments.get("target")
    backend = arguments.get("backend")
    if target is not None:
        return convert.target_of(target, convert.backend_name(backend) if backend else None)
    if backend is not None:
        return convert.target_of(backend, convert.backend_name(backend))
    return convert.target_from_arguments(
        arguments.get("basis_gates"), arguments.get("coupling_map")
    )


def _chained_callback(
    context: HookContext, record: Transpile, user_callback: Any
) -> Callable[..., None]:
    state: dict[str, Any] = {"signature": None, "properties": None}

    def callback(**details: Any) -> None:
        try:
            record.passes.append(_pass_record(context, details, state))
        except Exception as error:  # a pass we can't describe must not stop the transpile
            context.recorder.hook_error("transpile", error)
        if user_callback is not None:
            user_callback(**details)

    return callback


def _pass_record(context: HookContext, details: dict[str, Any], state: dict[str, Any]) -> Pass:
    dag = details.get("dag")
    depth, size = _depth_size(dag)
    signature = _fingerprint(dag, depth, size)
    changed = state["signature"] is None or signature != state["signature"]
    state["signature"] = signature
    added, removed, altered = _property_changes(context, details.get("property_set"), state)
    snapshots = context.config.transpile_snapshots
    keep = dag is not None and (snapshots == "all" or (snapshots == "changed" and changed))
    return Pass(
        name=_pass_name(details.get("pass_")),
        duration=float(details.get("time", 0.0) or 0.0),
        depth=depth,
        size=size,
        changed=changed,
        props_added=added,
        props_removed=removed,
        props_changed=altered,
        circuit_b64=_dag_b64(dag) if keep else None,
    )


def _property_changes(
    context: HookContext, property_set: Any, state: dict[str, Any]
) -> tuple[list[str], list[str], list[str]]:
    """Return the property-set keys added, removed and changed since the previous pass."""
    if context.config.capture_property_set == "none":
        return [], [], []
    current = _property_reprs(property_set)
    previous: dict[str, str] = state["properties"] or {}
    state["properties"] = current
    added = sorted(k for k in current if k not in previous)
    removed = sorted(k for k in previous if k not in current)
    altered = sorted(k for k, v in current.items() if k in previous and previous[k] != v)
    return added, removed, altered


def _pass_name(pass_instance: Any) -> str:
    namer = getattr(pass_instance, "name", None)
    return str(namer()) if callable(namer) else type(pass_instance).__name__


def _depth_size(dag: Any) -> tuple[int | None, int | None]:
    if dag is None:
        return None, None
    try:
        return int(dag.depth(recurse=True)), int(dag.size(recurse=True))
    except (AttributeError, TypeError, ValueError):
        return None, None


def _fingerprint(dag: Any, depth: int | None, size: int | None) -> tuple[Any, ...]:
    """Return a structural signature of ``dag``, covering wires and placement, not only counts."""
    try:
        qubits = {bit: i for i, bit in enumerate(dag.qubits)}
        clbits = {bit: i for i, bit in enumerate(dag.clbits)}
        nodes = tuple(
            (
                node.name,
                tuple(qubits.get(q, -1) for q in node.qargs),
                tuple(clbits.get(c, -1) for c in node.cargs),
            )
            for node in dag.topological_op_nodes()
        )
        return (len(qubits), len(clbits), depth, size, nodes)
    except (AttributeError, TypeError):
        return (None, depth, size)


def _property_reprs(property_set: Any) -> dict[str, str]:
    result: dict[str, str] = {}
    try:
        items = list(dict(property_set).items())
    except (TypeError, ValueError):
        return result
    for key, value in items:
        try:
            result[str(key)] = repr(value)
        except Exception:  # a value whose repr raises still counts as present
            result[str(key)] = f"<{type(value).__name__}>"
    return result


def _dag_b64(dag: Any) -> str | None:
    try:
        from qiskit.converters import dag_to_circuit

        return convert.qpy_b64(dag_to_circuit(dag))
    except Exception:  # snapshots are best effort; the pass is still recorded
        return None
