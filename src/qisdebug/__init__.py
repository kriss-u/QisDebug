"""QisDebug: a findings-first debugger for Qiskit, being rebuilt for 1.0.

The 0.2 implementation (replay timelines, watches, breakpoints, the Textual
and pywebview viewers, and the 26-tool MCP server) has been removed. The 1.0
design that replaces it is in ``docs/designs/qisdebug_1_0_design.md``. Until
its stages land, this package exposes only its version. Install
``qisdebug<1`` for the 0.2 release.
"""

from __future__ import annotations

__version__ = "0.2.0"

__all__ = ["__version__"]
