"""``python -m qisdebug.tui [RUN]``: show a run in the terminal (the newest if none is given)."""

from __future__ import annotations

import sys

from ..core.viewer import open_from_arguments
from . import open_tui


def main(argv: list[str] | None = None) -> int:
    """Show the terminal view of the run named by the first argument and return an exit code."""
    return open_from_arguments(open_tui, sys.argv[1:] if argv is None else argv)


if __name__ == "__main__":
    sys.exit(main())
