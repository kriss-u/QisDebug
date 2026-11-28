"""The ``qisdebug-mcp`` server: six findings-first tools for coding agents.

The console script is always installed; the server itself needs the ``mcp``
extra. Without it, :func:`main` prints the install line and exits with code
2 instead of raising an ``ImportError``. The tools are plain functions in
:mod:`.tools`, so they work (and are tested) without ``mcp`` installed.
"""

from __future__ import annotations

import argparse
import importlib.util
import sys
from collections.abc import Sequence
from pathlib import Path

from ..core.errors import ExtraMissingError

EXIT_MISSING_EXTRA = 2


def main(argv: Sequence[str] | None = None) -> int:
    """Start the MCP server on stdio, rooted at ``--root`` (default: the current directory)."""
    parser = argparse.ArgumentParser(
        prog="qisdebug-mcp", description="QisDebug MCP server (stdio)."
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=Path.cwd(),
        help="workspace root; scripts outside it are refused (default: current directory)",
    )
    args = parser.parse_args(list(sys.argv[1:] if argv is None else argv))
    if importlib.util.find_spec("mcp") is None:
        print(f"qisdebug-mcp: {ExtraMissingError('mcp', 'The MCP server')}", file=sys.stderr)
        return EXIT_MISSING_EXTRA
    from .server import serve

    serve(args.root)
    return 0


__all__ = ["main"]
