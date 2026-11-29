"""The table of monkeypatches the active session installed.

There is one session per process, so this is a plain table: check that the
target exists, install the wrapper, remember the original, and put every
original back on :func:`restore_all`. A missing target is reported to the
caller, which records it in the run's coverage instead of raising.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from typing import Any

_lock = threading.Lock()
_installed: list[tuple[Any, str, Any, bool]] = []


def patch(owner: Any, attribute: str, factory: Callable[[Callable[..., Any]], Any]) -> bool:
    """Replace ``owner.attribute`` with ``factory(original)``; return False if it doesn't exist."""
    if owner is None:
        return False
    original = getattr(owner, attribute, None)
    if original is None:
        return False
    with _lock:
        defined_locally = attribute in vars(owner)
        # Keep the attribute as the class holds it: getattr unwraps a
        # staticmethod into a plain function, which restored as-is would be
        # bound to the instance on the next call.
        saved = vars(owner)[attribute] if defined_locally else original
        setattr(owner, attribute, factory(original))
        _installed.append((owner, attribute, saved, defined_locally))
    return True


def restore_all() -> list[str]:
    """Undo every patch, newest first; return the names that failed to restore."""
    failed: list[str] = []
    with _lock:
        while _installed:
            owner, attribute, original, defined_locally = _installed.pop()
            try:
                if defined_locally:
                    setattr(owner, attribute, original)
                else:
                    delattr(owner, attribute)
            except (AttributeError, TypeError):
                failed.append(f"{getattr(owner, '__name__', owner)}.{attribute}")
    return failed


def installed() -> list[str]:
    """Return the ``Owner.attribute`` names currently patched."""
    with _lock:
        return [f"{getattr(owner, '__name__', owner)}.{attr}" for owner, attr, _, _ in _installed]
