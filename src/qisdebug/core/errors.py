"""Exceptions QisDebug raises to its callers.

Hooks never raise into user code; these are for the public API and the
surfaces, where a caller asked for something that cannot be done.
"""

from __future__ import annotations


class QisDebugError(Exception):
    """Base class for every error QisDebug raises."""


class RunNotFoundError(QisDebugError):
    """No run file exists at the requested path, or no run has been recorded."""


class RunSchemaError(QisDebugError):
    """A run file's schema version is not one this release can read."""


class ExtraMissingError(QisDebugError):
    """A feature needs an optional extra that is not installed."""

    def __init__(self, extra: str, feature: str) -> None:
        self.extra = extra
        self.install_line = f'pip install "qisdebug[{extra}]"'
        super().__init__(f"{feature} needs the {extra} extra: {self.install_line}")


class AssertionFailedError(QisDebugError, AssertionError):
    """An ``assert_*`` expectation failed and ``Config.raise_on_assert`` is set."""
