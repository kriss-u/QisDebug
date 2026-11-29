"""Recording circuit construction: appends, compose, and circuits derived from others.

On Qiskit 2.x the gate methods (``h``, ``cx``, ...) and ``barrier`` call
``QuantumCircuit._append``; ``measure``, ``reset`` and ``unitary`` go through
``append`` first. ``compose`` reaches neither. Rather than parse the many
argument forms these methods accept, the wrappers compare ``circuit.data``
before and after the original call and record exactly what landed, after
broadcasting.

Calls that build a *new* circuit from an existing one (``copy``,
``assign_parameters``, ``compose`` without ``inplace``, ``inverse``,
``power``) produce a new program linked to its parent by a lineage edge, so
copies never share an identity with their source.
"""

from __future__ import annotations

import functools
import inspect
import sys
from collections.abc import Callable, Mapping
from typing import Any

from ...core import patches
from ...core.model import LineageVia, Use
from . import Reentry, active

_probe = {"hits": 0}

DERIVATIONS: tuple[tuple[str, LineageVia], ...] = (
    ("copy", "copy"),
    ("assign_parameters", "assign_parameters"),
    ("inverse", "inverse"),
    ("power", "power"),
)


def probe_hits() -> int:
    """Return how many times an append wrapper has run, for the install self-check."""
    return _probe["hits"]


def install(circuit_cls: Any) -> tuple[bool, list[str]]:
    """Patch ``circuit_cls``; return whether appends are recorded and which targets were missing."""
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
    return applied, missing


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
                            context.recorder.add_use(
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
                with context.recorder.suspended():
                    result = original(self, *args, **kwargs)
                try:
                    site = context.append_site(self, frame)
                    if site is not None:
                        details = (
                            _binding_details(signature, self, args, kwargs)
                            if via == "assign_parameters"
                            else {}
                        )
                        child = result if result is not None and hasattr(result, "data") else None
                        if child is not None:
                            context.derive(self, child, via, site, **details)
                        elif via == "assign_parameters":
                            context.derive(self, self, via, site, **details)
                except Exception as error:  # never let recording break the user's circuit building
                    context.recorder.hook_error("construction", error)
            return result

        return wrapper

    return factory


def _binding_details(
    signature: inspect.Signature, circuit: Any, args: tuple[Any, ...], kwargs: dict[str, Any]
) -> dict[str, Any]:
    """Return whether ``assign_parameters`` got a positional sequence, and Qiskit's bind order."""
    try:
        values = signature.bind(circuit, *args, **kwargs).arguments.get("parameters")
    except TypeError:
        return {}
    return {
        "positional_binding": not isinstance(values, Mapping),
        "parameter_order": [str(getattr(p, "name", p)) for p in getattr(circuit, "parameters", [])],
    }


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
