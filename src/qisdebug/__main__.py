"""``python -m qisdebug script.py [args]``: the same as ``qisdebug run script.py [args]``."""

from __future__ import annotations

import sys

from .cli.main import main

if __name__ == "__main__":
    sys.exit(main(["run", *sys.argv[1:]]))
