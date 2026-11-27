"""Recording which counts keys the user's code reads.

``Result.get_counts`` is wrapped to tag each ``Counts`` it returns with the
execution and item it came from. ``Counts.__getitem__`` and ``Counts.get``
are wrapped to record a lookup when the direct caller is user code, so a
lookup inside Qiskit (``most_frequent``, plotting) is not mistaken for the
user's. Check C1 uses these reads to spot bit-order mistakes.

Counts returned by ``BitArray.get_counts`` (the Sampler path) are plain
dicts; their lookups are not recorded.
"""

from __future__ import annotations

import functools
import sys
from collections.abc import Callable
from typing import Any

from ...core import patches
from ...core.model import Read
from .. import convert
from . import active
from .execution import RESULT_TAG

COUNTS_TAG = "_qisdebug_counts"


def install(result_cls: Any, counts_cls: Any) -> tuple[bool, list[str]]:
    """Patch ``Result.get_counts`` and ``Counts`` lookups; return whether all applied."""
    missing = []
    if not patches.patch(result_cls, "get_counts", _get_counts_wrapper):
        missing.append("Result.get_counts")
    for attribute in ("__getitem__", "get"):
        if not patches.patch(counts_cls, attribute, _lookup_wrapper):
            missing.append(f"Counts.{attribute}")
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


def _item_index(experiment: Any, program_ids: list[str | None], result: Any) -> int | None:
    if experiment is None:
        return 0 if len(program_ids) == 1 else None
    if isinstance(experiment, int):
        return experiment
    program_id = convert.program_id_of(experiment)
    if program_id is not None and program_id in program_ids:
        return program_ids.index(program_id)
    if isinstance(experiment, str):
        try:
            names = [getattr(r.header, "name", None) for r in result.results]
            return names.index(experiment)
        except (AttributeError, ValueError):
            return None
    return None


def _tag(counts: Any, execution_id: str, index: int) -> None:
    try:
        setattr(counts, COUNTS_TAG, (execution_id, index))
    except (AttributeError, TypeError):
        pass


def _lookup_wrapper(original: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(original)
    def lookup(self: Any, key: Any, *args: Any) -> Any:
        value = original(self, key, *args)
        tag = getattr(self, COUNTS_TAG, None)
        if tag is None or not isinstance(key, str):
            return value
        context = active()
        if context is None:
            return value
        # Fast frame access; inspect.stack() reads every frame's source.
        frame = sys._getframe(1)  # pylint: disable=protected-access
        if not context.locator.is_user_code(frame.f_code):
            return value
        try:
            execution_id, index = tag
            context.recorder.add_read(
                Read(
                    execution=execution_id, item=index, key=key, at=context.locator.location(frame)
                )
            )
        except Exception as error:  # never let recording break a dictionary lookup
            context.recorder.hook_error("results", error)
        return value

    return lookup
