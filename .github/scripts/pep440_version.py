"""Rewrite the release version in its PEP 440 form during a release build.

semantic-release writes versions as semver (``1.0.0-beta.2``); the wheel's
metadata, ``qisdebug.__version__`` and pip should all say ``1.0.0b2``, so
tools comparing versions with ``packaging`` agree with the metadata.
"""

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[2]
PLACES = {
    ROOT / "pyproject.toml": r'^(version = ")([^"]+)(")$',
    ROOT / "src" / "qisdebug" / "__init__.py": r'^(__version__ = ")([^"]+)(")$',
}
LABELS = {"alpha": "a", "beta": "b", "rc": "rc"}
SEMVER_PRE = re.compile(r"^(\d+\.\d+\.\d+)-(alpha|beta|rc)\.(\d+)$")


def pep440(version: str) -> str:
    """Return ``version`` in PEP 440 form: ``1.0.0-beta.2`` becomes ``1.0.0b2``."""
    found = SEMVER_PRE.match(version)
    if found is None:
        return version
    release, label, number = found.groups()
    return f"{release}{LABELS[label]}{number}"


def main() -> None:
    """Rewrite the version line in each file, failing loudly if one is missing."""
    for path, pattern in PLACES.items():
        text = path.read_text(encoding="utf-8")
        updated, count = re.subn(
            pattern,
            lambda m: f"{m.group(1)}{pep440(m.group(2))}{m.group(3)}",
            text,
            count=1,
            flags=re.MULTILINE,
        )
        if count != 1:
            raise SystemExit(f"expected a version line in {path}")
        path.write_text(updated, encoding="utf-8")


if __name__ == "__main__":
    main()
