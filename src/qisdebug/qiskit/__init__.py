"""The Qiskit adapter. This is the only qisdebug package that imports Qiskit.

The core loads it by name (``qisdebug.core.adapter.load_adapter``) and calls
:func:`create_adapter`.
"""

from __future__ import annotations

from .adapter import QiskitAdapter


def create_adapter() -> QiskitAdapter:
    """Return a new Qiskit adapter."""
    return QiskitAdapter()


__all__ = ["QiskitAdapter", "create_adapter"]
