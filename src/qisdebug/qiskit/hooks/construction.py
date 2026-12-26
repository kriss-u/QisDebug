"""Recording circuit construction: appends, compose, and circuits derived from others.

On Qiskit 2.x the gate methods (``h``, ``cx``, ...) and ``barrier`` call
``QuantumCircuit._append``; ``measure``, ``reset`` and ``unitary`` go through
``append`` first. ``compose`` reaches neither. Rather than parse the many
argument forms these methods accept, the wrappers compare ``circuit.data``
before and after the original call and record exactly what landed, after
broadcasting.

Calls that build a *new* circuit from an existing one (``copy``,
``assign_parameters``, ``compose`` without ``inplace``, ``inverse``,
``power``, ``remove_final_measurements(inplace=False)``) produce a new
program linked to its parent by a lineage edge, so copies never share an
identity with their source. Their instructions are read from the circuit
returned, since some rebuild it out of sight of the append hooks
(``remove_final_measurements`` replaces the circuit's data, then appends
the gates it keeps).
"""

from __future__ import annotations

import functools
import inspect
import math
import sys
from collections.abc import Callable, Mapping, Sequence, ValuesView
from types import FrameType
from typing import Any

import numpy as np

from ...core import patches
from ...core.model import LineageVia, Use
from . import Reentry, active

_probe = {"hits": 0}
_circuit_class: dict[str, Any] = {}

REREADABLE = (Sequence, ValuesView, np.ndarray)

DERIVATIONS: tuple[tuple[str, LineageVia], ...] = (
    ("copy", "copy"),
    ("assign_parameters", "assign_parameters"),
    ("inverse", "inverse"),
    ("power", "power"),
    ("remove_final_measurements", "remove_final_measurements"),
)


STATIC_CONSTRUCTORS: tuple[tuple[str, LineageVia], ...] = (
    ("from_qasm_str", "from_qasm_str"),
    ("from_qasm_file", "from_qasm_file"),
    ("from_instructions", "from_instructions"),
)


def probe_hits() -> int:
    """Return how many times an append wrapper has run, for the install self-check."""
    return _probe["hits"]


def install(circuit_cls: Any) -> tuple[bool, list[str]]:
    """Patch ``circuit_cls``; return whether appends are recorded and which targets were missing."""
    _circuit_class["class"] = circuit_cls
    missing: list[str] = []
    applied = False
    for attribute in ("append", "_append"):
        if patches.patch(circuit_cls, attribute, _append_wrapper):
            applied = True
        else:
            missing.append(f"QuantumCircuit.{attribute}")
    if not patches.patch(circuit_cls, "compose", _compose_wrapper):
        missing.append("QuantumCircuit.compose")
    for attribute, via in DERIVATIONS:
        if not patches.patch(circuit_cls, attribute, _derivation_factory(via)):
            missing.append(f"QuantumCircuit.{attribute}")
    for attribute, via in STATIC_CONSTRUCTORS:
        if not patches.patch(circuit_cls, attribute, _instance_call_factory(via)):
            missing.append(f"QuantumCircuit.{attribute}")
    return applied, missing


def _appended_circuit(args: tuple[Any, ...], kwargs: Mapping[str, Any]) -> Any:
    """Return the circuit passed to ``append`` as the instruction, or None for a gate."""
    operation = args[0] if args else kwargs.get("instruction")
    circuit_cls = _circuit_class.get("class")
    return operation if circuit_cls is not None and isinstance(operation, circuit_cls) else None


def _append_wrapper(original: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(original)
    def wrapper(self: Any, *args: Any, **kwargs: Any) -> Any:
        _probe["hits"] += 1
        context = active()
        if context is None:
            return original(self, *args, **kwargs)
        # Fast frame access; inspect.stack() reads every frame's source.
        frame = sys._getframe(1)  # pylint: disable=protected-access
        with Reentry():
            before = len(self.data)
            result = original(self, *args, **kwargs)
            try:
                site = context.append_site(self, frame)
                if site is not None:
                    appended = _appended_circuit(args, kwargs)
                    if appended is not None:
                        appended_id = context.ensure_program(appended, site[0])
                        context.recorder.observe(
                            Use(
                                program=appended_id,
                                version=context.recorder.version(appended_id),
                                via="append",
                                at=site[0],
                            )
                        )
                    program_id = context.ensure_program(self, site[0], baseline=before)
                    context.refresh_width(self, program_id)
                    context.record_instructions(self, program_id, before, site, "append")
            except Exception as error:  # never let recording break the user's circuit building
                context.recorder.hook_error("construction", error)
        return result

    return wrapper


def _compose_wrapper(original: Callable[..., Any]) -> Callable[..., Any]:
    signature = inspect.signature(original)

    @functools.wraps(original)
    def wrapper(self: Any, *args: Any, **kwargs: Any) -> Any:
        context = active()
        if context is None:
            return original(self, *args, **kwargs)
        # Fast frame access; inspect.stack() reads every frame's source.
        frame = sys._getframe(1)  # pylint: disable=protected-access
        try:
            arguments = signature.bind(self, *args, **kwargs).arguments
        except TypeError:
            return original(self, *args, **kwargs)
        inplace = bool(arguments.get("inplace", False))
        front = bool(arguments.get("front", False))
        other = arguments.get("other")
        with Reentry():
            before = len(self.data)
            with context.recorder.suspended():
                result = original(self, *args, **kwargs)
            try:
                site = context.append_site(self, frame)
                if site is not None:
                    other_id = None
                    if hasattr(other, "data"):
                        other_id = context.ensure_program(other, site[0])
                    if inplace:
                        if other_id is not None:
                            context.recorder.observe(
                                Use(
                                    program=other_id,
                                    version=context.recorder.version(other_id),
                                    via="compose",
                                    at=site[0],
                                )
                            )
                        program_id = context.ensure_program(self, site[0], baseline=before)
                        context.refresh_width(self, program_id)
                        if front:
                            context.recorder.hook_error(
                                "construction",
                                RuntimeError(
                                    f"compose(front=True) at {site[0].file}:{site[0].line} "
                                    "not recorded op by op"
                                ),
                            )
                        else:
                            context.record_instructions(self, program_id, before, site, "compose")
                    elif result is not None and hasattr(result, "data"):
                        context.derive(self, result, "compose", site, other=other_id)
            except Exception as error:  # never let recording break the user's circuit building
                context.recorder.hook_error("construction", error)
        return result

    return wrapper


def _derivation_factory(via: LineageVia) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    def factory(original: Callable[..., Any]) -> Callable[..., Any]:
        signature = inspect.signature(original)

        @functools.wraps(original)
        def wrapper(self: Any, *args: Any, **kwargs: Any) -> Any:
            context = active()
            if context is None:
                return original(self, *args, **kwargs)
            # Fast frame access; inspect.stack() reads every frame's source.
            frame = sys._getframe(1)  # pylint: disable=protected-access
            with Reentry():
                details = {}
                if via == "assign_parameters":
                    # Read before the call: bound in place, the circuit has no parameters left.
                    with context.recorder.suspended():
                        details = _binding_details(signature, self, args, kwargs)
                with context.recorder.suspended():
                    result = original(self, *args, **kwargs)
                try:
                    site = context.append_site(self, frame)
                    if site is not None:
                        child = result if result is not None and hasattr(result, "data") else None
                        if child is not None:
                            context.derive(self, child, via, site, **details)
                        elif via == "assign_parameters":
                            context.derive(self, self, via, site, **details)
                        elif via == "remove_final_measurements":
                            context.recorder.hook_error(
                                "construction",
                                RuntimeError(
                                    f"remove_final_measurements() at {site[0].file}:"
                                    f"{site[0].line} changed the circuit in place; the "
                                    "measurements it removed stay in the record"
                                ),
                            )
                except Exception as error:  # never let recording break the user's circuit building
                    context.recorder.hook_error("construction", error)
            return result

        return wrapper

    return factory


class _StaticConstructor:
    """A static constructor (``from_qasm_str`` and the like), watched from both sides.

    These build a circuit outside ``append`` (QASM is parsed in Rust), so
    the circuit they return is recorded here, its instructions at the line
    that called the constructor. Called as ``QuantumCircuit.from_qasm_str``
    that is all. Called through a circuit, as ``qc.from_qasm_str(text)``,
    it still returns a new circuit and leaves ``qc`` unchanged, which is
    easy to miss, so the new circuit is recorded as derived from ``qc`` and
    S1 reports it if it is never used.
    """

    _via: LineageVia

    def __init__(self, function: Callable[..., Any], via: LineageVia) -> None:
        self._function = function
        self._via = via

        @functools.wraps(function)
        def through_class(*args: Any, **kwargs: Any) -> Any:
            # Fast frame access; inspect.stack() reads every frame's source.
            return self._call_through_class(sys._getframe(1), *args, **kwargs)  # pylint: disable=protected-access

        self._through_class = through_class
        functools.update_wrapper(self, function)

    def __get__(self, instance: Any, owner: type | None = None) -> Callable[..., Any]:
        if instance is None:
            return self._through_class
        return functools.partial(self._call_through, instance)

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        return self._function(*args, **kwargs)

    def _call_through_class(self, frame: FrameType, *args: Any, **kwargs: Any) -> Any:
        """Call the constructor and record the circuit it built, if ``frame`` is the user's code."""
        context = active()
        if context is None:
            return self._function(*args, **kwargs)
        with Reentry():
            with context.recorder.suspended():
                result = self._function(*args, **kwargs)
            try:
                if context.locator.is_user_code(frame.f_code) and hasattr(result, "data"):
                    site = context.site(frame)
                    if site is not None:
                        program_id = context.ensure_program(result, site[0], baseline=0)
                        context.record_instructions(result, program_id, 0, site, "append")
            except Exception as error:  # never let recording break the user's circuit building
                context.recorder.hook_error("construction", error)
        return result

    def _call_through(self, instance: Any, *args: Any, **kwargs: Any) -> Any:
        """Call the constructor for ``instance.<name>(...)`` and record what it returned."""
        context = active()
        if context is None:
            return self._function(*args, **kwargs)
        # Fast frame access; inspect.stack() reads every frame's source.
        frame = sys._getframe(1)  # pylint: disable=protected-access
        with Reentry():
            with context.recorder.suspended():
                result = self._function(*args, **kwargs)
            try:
                site = context.append_site(instance, frame)
                if site is not None and hasattr(result, "data"):
                    context.derive(instance, result, self._via, site)
            except Exception as error:  # never let recording break the user's circuit building
                context.recorder.hook_error("construction", error)
        return result


def _instance_call_factory(via: LineageVia) -> Callable[[Callable[..., Any]], _StaticConstructor]:
    def factory(original: Callable[..., Any]) -> _StaticConstructor:
        return _StaticConstructor(original, via)

    return factory


def _binding_details(
    signature: inspect.Signature, circuit: Any, args: tuple[Any, ...], kwargs: dict[str, Any]
) -> dict[str, Any]:
    """Return how ``assign_parameters`` was called: by position or not, Qiskit's order, the values.

    This runs before the user's call, so it raises nothing.
    """
    try:
        values = signature.bind(circuit, *args, **kwargs).arguments.get("parameters")
        parameters = list(circuit.parameters)
        return {
            "positional_binding": not isinstance(values, Mapping),
            "parameter_order": [str(p.name) for p in parameters],
            "parameter_values": _numbers(parameters, values),
        }
    except Exception:  # a call Qiskit itself refuses, or a mapping or sequence of the user's own
        return {}


def _numbers(parameters: list[Any], values: Any) -> list[float | None] | None:
    """Return the number given to each of ``parameters``, or None if any was not a real number.

    A mapping may be keyed by a parameter, its name or a whole vector; a
    parameter it leaves out is None. Only containers known to give their
    values again are read: reading an iterator here, even one with a length,
    would leave the user's call nothing to read.
    """
    if not isinstance(values, Mapping):
        if not isinstance(values, REREADABLE) or len(values) != len(parameters):
            return None
        given = {p.name: value for p, value in zip(parameters, values)}
    else:
        given = {}
        for key, value in values.items():
            if hasattr(key, "params"):
                if not isinstance(value, REREADABLE):
                    return None
                given.update({p.name: v for p, v in zip(key.params, value)})
            else:
                given[getattr(key, "name", key)] = value
    try:
        found = [None if p.name not in given else float(given[p.name]) for p in parameters]
    except (TypeError, ValueError, RuntimeError):  # an expression, or a complex number
        return None
    return found if all(n is None or math.isfinite(n) for n in found) else None


def reached_by_gate_methods(circuit_cls: Any) -> bool:
    """Return whether ``circuit.h(0)`` reaches a patched append on the installed Qiskit.

    Call this before the hook context is set: with a session active, the
    probe circuit would otherwise be recorded as a program of the user's.
    """
    before = probe_hits()
    try:
        circuit_cls(1).h(0)
    except Exception:  # a broken Qiskit install; report the layer as not covering gate methods
        return False
    return probe_hits() > before
