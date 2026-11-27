"""``python -m qisdebug.cli``: the ``qisdebug`` command, where the console script is missing."""

from __future__ import annotations

import sys

from .main import main

if __name__ == "__main__":
    sys.exit(main())
