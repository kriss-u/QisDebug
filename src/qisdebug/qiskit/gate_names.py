"""Gates of the user's own named like an operation Qiskit or a backend knows by name.

Simulators, Aer and the transpiler know Qiskit's standard gates by name,
and a backend knows its own instructions (Aer's ``mcx``, ``kraus``) the same
way, so a gate of the user's under such a name runs as that operation,
whatever its definition holds. :func:`shadowed` finds the ones whose
definitions do something else. It runs on the shadow thread, from
:func:`.shadow.shadowed_gates`.
"""

from __future__ import annotations

from typing import Any, NamedTuple

import numpy as np

MAX_DEFINITION_DEPTH = 8
TRIAL_SEED = 1729


class ShadowedGate(NamedTuple):
    """A gate of the user's own named like an operation a backend or the transpiler knows.

    ``standard`` names that operation (``HGate``, or ``mcx`` for one a
    backend knows), and ``compared`` says whether its matrix was found to
    differ from the gate's; when False the operation has no matrix to compare
    with, as for most instructions only a backend knows. ``path`` names the
    gates whose definitions hold it, outermost first.
    """

    name: str
    standard: str
    path: list[str]
    compared: bool = True


def _standard_operations() -> dict[str, Any]:
    """Return Qiskit's standard operations by name, and ``barrier``, which backends also know."""
    from qiskit.circuit import Barrier
    from qiskit.circuit.library import get_standard_gate_name_mapping

    return {**get_standard_gate_name_mapping(), "barrier": Barrier(1)}


def _multi_controlled(name: str, width: int) -> Any:
    """Return what a backend runs for a multi-controlled ``name`` on ``width`` qubits, or None.

    Aer runs ``mcx`` on n qubits as an X controlled on the first n - 1, and
    likewise for the other ``mc`` names, whatever the gate holds.
    """
    from qiskit.circuit.library import MCXGate, SwapGate, SXGate, YGate, ZGate

    targets = {"mcy": (YGate, 1), "mcz": (ZGate, 1), "mcsx": (SXGate, 1), "mcswap": (SwapGate, 2)}
    if name in ("mcx", "mcx_gray"):
        return MCXGate(width - 1) if width > 1 else None
    if name not in targets:
        return None
    gate, size = targets[name]
    return gate().control(width - size) if width > size else None


def _base_class(standard: Any) -> type:
    """Return a standard operation's public class: ``HGate``, not the singleton behind it."""
    return getattr(standard, "base_class", type(standard))


def _own(operation: Any) -> bool:
    """Return whether ``operation`` is the user's: a gate made from a definition, or their class."""
    from qiskit import circuit

    cls = type(operation)
    return cls in (circuit.Gate, circuit.Instruction) or not cls.__module__.startswith("qiskit")


class _Trial(NamedTuple):
    """An operation's parameter values and definition, with any free parameter set to a value."""

    params: list[Any]
    definition: Any


def _trial(operation: Any) -> _Trial | None:
    """Return ``operation`` with values for its free parameters, the same ones each time.

    A gate whose parameters get values only when it runs (a Sampler PUB)
    still has a matrix for any value; one shared random value per
    parameter compares it with the standard gate. None when it cannot be
    bound.
    """
    from qiskit.circuit import ParameterExpression

    free = {
        parameter
        for param in operation.params
        if isinstance(param, ParameterExpression)
        for parameter in param.parameters
    }
    if not free:
        return _Trial(list(operation.params), operation.definition)
    generator = np.random.default_rng(TRIAL_SEED)
    values = {parameter: float(generator.uniform(0.3, 2.8)) for parameter in sorted(free, key=str)}
    try:
        params = [
            float(param.bind(values)) if isinstance(param, ParameterExpression) else param
            for param in operation.params
        ]
        definition = operation.definition.assign_parameters(
            {p: values[p] for p in operation.definition.parameters}
        )
    except Exception:  # a definition with parameters the gate does not list: unknown
        return None
    return _Trial(params, definition)


def _differs(expected: Any, trial: _Trial) -> bool:
    """Return whether ``trial``'s definition does something other than ``expected``."""
    from qiskit.quantum_info import Operator

    try:
        return not Operator(trial.definition).equiv(Operator(expected))
    except Exception:  # no matrix for the definition (it measures or resets): it differs
        return True


class _Expected(NamedTuple):
    """What a known name stands for: its label and the operation, None when it fits no gate."""

    label: str
    operation: Any
    compared: bool = True


def _standard_expected(standard: Any, operation: Any, trial: _Trial) -> _Expected:
    """Return the standard operation ``operation`` is taken for, built with its parameters."""
    from qiskit.circuit import Gate

    label = _base_class(standard).__name__
    if not isinstance(standard, Gate) or operation.num_qubits != standard.num_qubits:
        return _Expected(label, None)
    try:
        return _Expected(label, _base_class(standard)(*trial.params))
    except Exception:  # parameters that do not fit the standard gate: it differs
        return _Expected(label, None)


def _expected(operation: Any, known: _Known, trial: _Trial) -> _Expected | None:
    """Return what ``operation``'s name stands for, or None when no tool knows the name."""
    standard = known.standards.get(operation.name)
    if standard is not None:
        return _standard_expected(standard, operation, trial)
    if operation.name not in known.backend:
        return None
    backend = _multi_controlled(operation.name, operation.num_qubits)
    return _Expected(operation.name, backend, compared=backend is not None)


def _named_like(operation: Any, known: _Known) -> ShadowedGate | None:
    """Return what ``operation`` is taken for when its name is known and it does something else."""
    trial = _trial(operation)
    expected = None if trial is None else _expected(operation, known, trial)
    if trial is None or expected is None:
        return None
    if expected.operation is not None and not _differs(expected.operation, trial):
        return None
    return ShadowedGate(operation.name, expected.label, [], compared=expected.compared)


class _Known(NamedTuple):
    """The operation names the run's tools know: Qiskit's standard ones and the backend's."""

    standards: dict[str, Any]
    backend: frozenset[str]


def _shadowing(operation: Any, known: _Known, depth: int) -> ShadowedGate | None:
    """Return the first own gate named like a known operation, in ``operation`` or its body."""
    standard = known.standards.get(operation.name)
    if standard is not None and isinstance(operation, _base_class(standard)):
        return None
    if operation.definition is None:
        return None
    if _own(operation) or standard is not None:
        found = _named_like(operation, known)
        if found is not None:
            return found
    if depth >= MAX_DEFINITION_DEPTH:
        return None
    for item in operation.definition.data:
        inner = _shadowing(item.operation, known, depth + 1)
        if inner is not None:
            return inner._replace(path=[operation.name, *inner.path])
    return None


def shadowed(circuit: Any, backend_names: frozenset[str]) -> dict[int, ShadowedGate]:
    """Return, by position, the user's own gates named like a known operation but acting otherwise.

    A gate without a definition is taken to mean the known operation.
    Definitions are searched, since unrolling one reaches the same name.
    """
    known = _Known(_standard_operations(), backend_names)
    found = {}
    for position, item in enumerate(circuit.data):
        shadowed_gate = _shadowing(item.operation, known, 0)
        if shadowed_gate is not None:
            found[position] = shadowed_gate
    return found
