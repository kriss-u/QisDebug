"""Assertions: expectations written in the user's code, checked after the run.

``assert_state``, ``assert_distribution`` and ``assert_equivalent`` cost one
attribute check when no session is recording, so they can stay in code that
runs without qisdebug. They never turn recording on.

While recording, each call snapshots the circuit as it is at that moment
(its program, how many instructions it holds, and its bytes) together with
the expectation and the source line. Nothing is simulated in the user's
process: the analyzer evaluates the snapshot and reports a failed assertion
as a ``D1`` finding. An assertion never raises in the user's program unless
``Config.raise_on_assert`` is set, and then only from :func:`qisdebug.end`.

A malformed expectation is recorded as a recording error in the run's
coverage instead of raising, so code behaves the same with and without
recording.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from typing import Any, NamedTuple

import numpy as np

from . import session as _session
from .model import Assertion, AssertionKind
from .source import caller_frame

ZERO_AMPLITUDE = 1e-12


def assert_state(
    circuit: object, expected: Any, *, atol: float = 1e-6, label: str | None = None
) -> None:
    """Expect ``circuit``, as built so far, to prepare the state ``expected`` from all zeros.

    ``expected`` is anything numpy can turn into a vector of ``2**n``
    amplitudes (a list, an array, a Qiskit ``Statevector``), or a mapping
    from basis labels (qubit 0 on the right) to amplitudes. The comparison
    ignores global phase: it passes when the fidelity is at least
    ``1 - atol``.
    """
    active = _session.active()
    if active is None:
        return
    _record(active, circuit, _Pending("state", lambda: _amplitudes(expected), atol, label))


def assert_distribution(
    circuit: object,
    expected: Mapping[str, float],
    *,
    atol: float = 1e-3,
    label: str | None = None,
) -> None:
    """Expect ``circuit``'s outcome probabilities to be ``expected``.

    If the circuit measures, keys are count keys as Qiskit prints them;
    otherwise they are basis labels of all qubits. It passes when the total
    variation distance is at most ``atol``.
    """
    active = _session.active()
    if active is None:
        return
    _record(
        active, circuit, _Pending("distribution", lambda: _probabilities(expected), atol, label)
    )


def assert_equivalent(circuit: object, reference: object, *, label: str | None = None) -> None:
    """Expect ``circuit`` to implement the same unitary as ``reference``, up to global phase."""
    active = _session.active()
    if active is None:
        return
    _record(active, circuit, _Pending("equivalent", lambda: None, 0.0, label, reference))


class _Pending(NamedTuple):
    """An assertion's arguments; ``expected`` is built lazily, so a bad value is caught."""

    kind: AssertionKind
    expected: Callable[[], dict[str, list[float]] | dict[str, float] | None]
    atol: float
    label: str | None
    reference: object = None


def _record(active: _session.Session, circuit: object, pending: _Pending) -> None:
    recorder = active.recorder
    kind = pending.kind
    try:
        site = active.locator.call_site(caller_frame(2))
        at = site[0] if site is not None else None
        tracked = active.adapter.track(circuit, at)
        if tracked is None:
            raise TypeError(f"assert_{kind} needs a circuit, got {type(circuit).__name__}")
        reference_b64 = None
        if pending.reference is not None:
            reference_b64 = active.adapter.serialize(pending.reference)
            if reference_b64 is None:
                name = type(pending.reference).__name__
                raise TypeError(f"cannot serialize the reference ({name})")
        recorder.add_assertion(
            Assertion(
                id=f"a{recorder.assertion_count() + 1}",
                program=tracked.program,
                upto_op=tracked.length,
                kind=kind,
                expected=pending.expected(),
                atol=pending.atol,
                label=pending.label,
                at=at,
                circuit_b64=tracked.circuit_b64,
                reference_b64=reference_b64,
            )
        )
    except Exception as error:  # an assertion must never break the user's program
        recorder.hook_error(f"assert_{kind}", error)


def _amplitudes(expected: Any) -> dict[str, list[float]]:
    """Return ``expected`` as ``{basis label: [re, im]}`` with zero amplitudes left out."""
    if isinstance(expected, Mapping):
        items = [(str(key), complex(value)) for key, value in expected.items()]
        widths = {len(key) for key, _ in items}
        if len(widths) > 1:
            raise ValueError("expected state labels must all have the same width")
    else:
        vector = np.asarray(expected, dtype=complex).ravel()
        width = int(round(math.log2(len(vector)))) if len(vector) else 0
        if len(vector) == 0 or 2**width != len(vector):
            raise ValueError(f"expected state has {len(vector)} amplitudes, not a power of two")
        label_width = max(width, 1)
        items = [(format(i, f"0{label_width}b"), complex(v)) for i, v in enumerate(vector)]
    return {
        key: [value.real, value.imag] for key, value in items if abs(value) > ZERO_AMPLITUDE
    }


def _probabilities(expected: Mapping[str, float]) -> dict[str, float]:
    """Return ``expected`` as plain ``{key: probability}``."""
    result = {str(key): float(value) for key, value in expected.items()}
    if any(value < 0 for value in result.values()):
        raise ValueError("expected probabilities must not be negative")
    return result
