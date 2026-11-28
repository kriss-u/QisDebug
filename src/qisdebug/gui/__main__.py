"""``python -m qisdebug.gui [RUN]``: open the window on a run (the newest if none is given)."""

from __future__ import annotations

import sys

from ..core.viewer import open_from_arguments
from . import open_window


def main(argv: list[str] | None = None) -> int:
    """Open the window on the run named by the first argument and return an exit code."""
    return open_from_arguments(open_window, sys.argv[1:] if argv is None else argv)


if __name__ == "__main__":
    sys.exit(main())
