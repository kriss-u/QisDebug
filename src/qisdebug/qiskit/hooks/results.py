"""Recording which counts keys the user's code reads.

``Result.get_counts`` is wrapped to tag each ``Counts`` it returns with the
execution and item it came from. ``Counts.__getitem__`` and ``Counts.get``
are wrapped to record a lookup when the direct caller is user code, so a
lookup inside Qiskit (``most_frequent``, plotting) is not mistaken for the
user's. Check C1 uses these reads to spot bit-order mistakes.

``Result.get_statevector`` is wrapped to record each statevector the
user's code reads, with its line, so check C2 can tell when the circuit
measured first and the state read is one random collapse.

On the Sampler path, ``BitArray.get_counts`` returns a plain dict, whose
lookups cannot be watched. For the bits of a recorded run, called from the
user's code with no ``loc``, it returns a :class:`RecordedCounts` instead:
a dict subclass that records lookups and otherwise behaves as the dict,
pickling back to a plain dict. Each register's bits record reads against
that register; ``join_data()`` bits record them against the whole circuit.

``marginal_counts`` is wrapped, in each namespace that holds it, to record the
indices the user's code gave it: it returns the bits in circuit order
whatever order they are listed in (check C5).
"""

from __future__ import annotations

import functools
import importlib
import sys
from collections.abc import Callable, Mapping
from typing import Any

from types import FrameType

from ...core import patches
from ...core.model import MarginalNote, Read, StateRead
from .. import convert
from . import active
from .execution import BITS_TAG, PUB_TAG, RESULT_TAG

COUNTS_TAG = "_qisdebug_counts"
_MARGINAL = "marginal_counts"
_MARGINAL_MODULES = ("qiskit.result", "qiskit.result.utils")


def install(
    result_cls: Any, counts_cls: Any, bits_cls: Any, pub_result_cls: Any
) -> tuple[bool, list[str]]:
    """Patch ``Result``/``Counts`` and the Sampler's ``BitArray``/``SamplerPubResult``.

    Return whether all applied and which targets were missing.
    """
    missing = []
    if not patches.patch(result_cls, "get_counts", _get_counts_wrapper):
        missing.append("Result.get_counts")
    if not patches.patch(result_cls, "get_statevector", _get_statevector_wrapper):
        missing.append("Result.get_statevector")
    for attribute in ("__getitem__", "get"):
        if not patches.patch(counts_cls, attribute, _lookup_wrapper):
            missing.append(f"Counts.{attribute}")
    if not patches.patch(bits_cls, "get_counts", _bits_counts_wrapper):
        missing.append("BitArray.get_counts")
    if not patches.patch(pub_result_cls, "join_data", _join_data_wrapper):
        missing.append("SamplerPubResult.join_data")
    modules = [importlib.import_module(name) for name in _MARGINAL_MODULES]
    applied = [patches.patch(module, _MARGINAL, _marginal_wrapper) for module in modules]
    if not all(applied):
        missing.append(_MARGINAL)
    return not missing, missing


def _get_counts_wrapper(original: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(original)
    def get_counts(self: Any, experiment: Any = None) -> Any:
        counts = original(self, experiment)
        tag = getattr(self, RESULT_TAG, None)
        if tag is None or active() is None:
            return counts
        execution_id, program_ids = tag
        if isinstance(counts, list):
            for index, entry in enumerate(counts):
                _tag(entry, execution_id, index)
        else:
            index = _item_index(experiment, program_ids, self)
            if index is not None:
                _tag(counts, execution_id, index)
        return counts

    return get_counts


def _get_statevector_wrapper(original: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(original)
    def get_statevector(self: Any, *args: Any, **kwargs: Any) -> Any:
        experiment = args[0] if args else kwargs.get("experiment")
        tag = getattr(self, RESULT_TAG, None)
        context = active()
        if tag is not None and context is not None:
            # Fast frame access; inspect.stack() reads every frame's source.
            frame = sys._getframe(1)  # pylint: disable=protected-access
            index = _item_index(experiment, tag[1], self)
            if index is not None and context.locator.is_user_code(frame.f_code):
                try:
                    context.recorder.observe(
                        StateRead(execution=tag[0], item=index, at=context.locator.location(frame))
                    )
                except Exception as error:  # never let recording break reading a result
                    context.recorder.hook_error("results", error)
        return original(self, *args, **kwargs)

    return get_statevector


def _item_index(experiment: Any, program_ids: list[str | None], result: Any) -> int | None:
    if experiment is None:
        return 0 if len(program_ids) == 1 else None
    if isinstance(experiment, int):
        return experiment
    program_id = convert.program_id_of(experiment)
    if program_id is not None and program_id in program_ids:
        return program_ids.index(program_id)
    # Qiskit finds an experiment by name, so the circuit before transpile
    # (whose copy ran, under the same name) finds it too.
    name = experiment if isinstance(experiment, str) else getattr(experiment, "name", None)
    if isinstance(name, str):
        try:
            names = [_header_name(r.header) for r in result.results]
            return names.index(name)
        except (AttributeError, ValueError):
            return None
    return None


def _header_name(header: Any) -> Any:
    """Return an experiment header's name, kept in a dict by Qiskit 2 and Aer."""
    return header.get("name") if isinstance(header, dict) else getattr(header, "name", None)


def _tag(counts: Any, execution_id: str, index: int) -> None:
    try:
        setattr(counts, COUNTS_TAG, (execution_id, index))
    except (AttributeError, TypeError):
        pass


def _lookup_wrapper(original: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(original)
    def lookup(self: Any, key: Any, *args: Any) -> Any:
        tag = getattr(self, COUNTS_TAG, None)
        if tag is not None:
            # Fast frame access; inspect.stack() reads every frame's source.
            _record_read(sys._getframe(1), key, tag[0], tag[1], None)  # pylint: disable=protected-access
        return original(self, key, *args)

    return lookup


def _record_read(
    frame: FrameType, key: Any, execution_id: str, index: int, register: str | None
) -> None:
    """Record a lookup of ``key`` made by the user's code at ``frame``.

    It is recorded before the lookup runs, so a key that is missing, and
    raises ``KeyError``, still counts as read: a misread key is often absent.
    """
    context = active()
    if context is None or not isinstance(key, str):
        return
    if not context.locator.is_user_code(frame.f_code):
        return
    try:
        context.recorder.observe(
            Read(
                execution=execution_id,
                item=index,
                key=key,
                at=context.locator.location(frame),
                creg=register,
            )
        )
    except Exception as error:  # never let recording break a dictionary lookup
        context.recorder.hook_error("results", error)


class RecordedCounts(dict[str, int]):
    """A Sampler counts dict that records the keys the user's code looks up."""

    __slots__ = ("_tag",)

    def __init__(self, counts: dict[str, int], tag: tuple[str, int, str | None]) -> None:
        """Hold ``counts`` and the run, item and register they came from."""
        super().__init__(counts)
        self._tag = tag

    def __getitem__(self, key: str) -> int:
        """Record the lookup, then look ``key`` up."""
        # Fast frame access; inspect.stack() reads every frame's source.
        _record_read(sys._getframe(1), key, *self._tag)  # pylint: disable=protected-access
        return super().__getitem__(key)

    def get(self, key: str, default: Any = None) -> Any:
        """Record the lookup, then look ``key`` up."""
        # Fast frame access; inspect.stack() reads every frame's source.
        _record_read(sys._getframe(1), key, *self._tag)  # pylint: disable=protected-access
        return super().get(key, default)

    def __reduce__(self) -> tuple[Any, ...]:
        """Pickle as a plain dict, so a saved copy never needs qisdebug to load."""
        return (dict, (dict(self),))


def _bits_counts_wrapper(original: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(original)
    def get_counts(self: Any, loc: Any = None) -> Any:
        counts = original(self, loc)
        tag = getattr(self, BITS_TAG, None)
        context = active()
        if tag is None or context is None or loc is not None or not isinstance(counts, dict):
            return counts
        # Fast frame access; inspect.stack() reads every frame's source.
        frame = sys._getframe(1)  # pylint: disable=protected-access
        if not context.locator.is_user_code(frame.f_code):
            return counts
        return RecordedCounts(counts, tag)

    return get_counts


def _marginal_wrapper(original: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(original)
    def marginal_counts(result: Any, *args: Any, **kwargs: Any) -> Any:
        marginal = original(result, *args, **kwargs)
        context = active()
        indices = args[0] if args else kwargs.get("indices")
        if context is None or indices is None:
            return marginal
        # Fast frame access; inspect.stack() reads every frame's source.
        frame = sys._getframe(1)  # pylint: disable=protected-access
        if context.locator.is_user_code(frame.f_code):
            try:
                asked = [int(index) for index in indices]
                context.recorder.observe(
                    MarginalNote(
                        at=context.locator.location(frame),
                        indices=asked,
                        same_either_way=_same_either_way(marginal, asked),
                    )
                )
            except Exception as error:  # never let recording break reading a result
                context.recorder.hook_error("results", error)
        return marginal

    return marginal_counts


def _same_either_way(marginal: Any, indices: list[int]) -> bool:
    """Return whether ``marginal`` reads the same with its bits in the order of ``indices``.

    ``marginal`` holds them in circuit order, the lowest index rightmost. A
    ``Result``, or counts formatted with other bits between, is not compared.
    """
    if not isinstance(marginal, Mapping) or any(len(key) != len(indices) for key in marginal):
        return False
    ordered = sorted(indices)
    width = len(indices)
    asked = {
        "".join(key[width - 1 - ordered.index(index)] for index in reversed(indices)): count
        for key, count in marginal.items()
    }
    return asked == dict(marginal)


def _join_data_wrapper(original: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(original)
    def join_data(self: Any, names: Any = None) -> Any:
        joined = original(self, names)
        tag = getattr(self, PUB_TAG, None)
        if tag is None or active() is None:
            return joined
        every = [str(name) for name in self.data.keys()]
        chosen = every if names is None else [str(name) for name in names]
        # Keys joined from every register, in order, read as the whole
        # circuit's; one register reads as that register. Any other
        # selection matches neither, so its reads are not recorded.
        if chosen == every or len(chosen) == 1:
            register = None if chosen == every else chosen[0]
            try:
                setattr(joined, BITS_TAG, (tag[0], tag[1], register))
            except (AttributeError, TypeError):
                pass
        return joined

    return join_data
