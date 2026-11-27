"""Resolving Qiskit internals without failing when they move.

Every patch target is looked up through :func:`resolve`, which returns None
instead of raising, so a missing internal becomes an entry in the run's
coverage rather than an ImportError in the user's program.
"""

from __future__ import annotations

import importlib
from importlib import metadata
from typing import Any


def resolve(module_path: str, attribute: str) -> Any | None:
    """Return ``module_path.attribute``, or None if either is missing."""
    try:
        module = importlib.import_module(module_path)
    except ImportError:
        return None
    return getattr(module, attribute, None)


def distribution_version(name: str) -> str | None:
    """Return the installed version of distribution ``name``, or None."""
    try:
        return metadata.version(name)
    except metadata.PackageNotFoundError:
        return None
