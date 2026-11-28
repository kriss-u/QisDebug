"""``python -m qisdebug.gui [RUN]``: open the window on a run (the newest if none is given)."""

from __future__ import annotations

import sys

from ..core import query
from ..core.errors import QisDebugError
from . import open_window


def main(argv: list[str] | None = None) -> int:
    """Open the window on the run named by the first argument and return an exit code."""
    args = sys.argv[1:] if argv is None else argv
    try:
        open_window(query.resolve_run(args[0] if args else None))
    except QisDebugError as error:
        print(f"qisdebug: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
