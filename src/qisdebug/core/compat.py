"""The SDK versions each check is known to work with.

A check runs on every version unless its adapter bounds it. A bound names a
package and the versions a check works on: from ``since`` (the first version
where it works) up to ``until`` (the first version where it stopped
working). Bounds are data, captured by running the pattern corpus on each
version (``bench/compat/probe.py``) and shipped by the adapter, because
whether a check works depends on the SDK behind it, not on the rule: the same
core check can hold for every Qiskit version and need a bound on Cirq.

The versions compared are those the run recorded, never the ones installed
where the analysis runs. A package the run did not record, or a version that
does not parse, leaves the check unbounded: a bound only ever turns a check
off when it is known not to work.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from packaging.version import InvalidVersion, Version
from pydantic import BaseModel, ConfigDict, RootModel, model_validator

from .model import Manifest


class Bound(BaseModel):
    """The versions of one package a check works on, and why it does not work outside them."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    package: str
    since: str | None = None
    until: str | None = None
    reason: str

    @model_validator(mode="after")
    def _limits(self) -> Bound:
        """Require at least one limit, each a valid version, in order."""
        if self.since is None and self.until is None:
            raise ValueError("a bound needs since, until or both")
        since = Version(self.since) if self.since is not None else None
        until = Version(self.until) if self.until is not None else None
        if since is not None and until is not None and since >= until:
            raise ValueError(f"since {since} is not before until {until}")
        return self

    def range_text(self) -> str:
        """Return the bound as a version range, ``>=2.4`` or ``>=2.4,<3.1``."""
        parts = [f">={self.since}" if self.since else "", f"<{self.until}" if self.until else ""]
        return ",".join(part for part in parts if part)

    def violation(self, versions: Mapping[str, str]) -> str | None:
        """Return why the recorded ``versions`` fall outside this bound, or None if they don't."""
        recorded = versions.get(self.package)
        if recorded is None:
            return None
        try:
            version = Version(recorded)
        except InvalidVersion:
            return None
        below = self.since is not None and version < Version(self.since)
        above = self.until is not None and version >= Version(self.until)
        if not below and not above:
            return None
        return f"{self.package} {recorded} is outside {self.range_text()}: {self.reason}"


class Bounds(RootModel[dict[str, list[Bound]]]):
    """Every bounded check of one adapter: its rule id and the bounds it must meet."""

    @classmethod
    def load(cls, path: Path) -> Bounds:
        """Read the bounds an adapter ships in ``path``."""
        return cls.model_validate_json(path.read_text(encoding="utf-8"))

    def outside(self, rule: str, versions: Mapping[str, str]) -> str | None:
        """Return why ``rule`` does not apply to ``versions``, or None when it does."""
        reasons = [
            reason
            for bound in self.root.get(rule, [])
            if (reason := bound.violation(versions)) is not None
        ]
        return "; ".join(reasons) or None


def package_versions(
    sdk_package: str, sdk_version: str | None, extras: Mapping[str, str]
) -> dict[str, str]:
    """Return the SDK's version and its optional packages' as one map, keyed by package."""
    versions = dict(extras)
    if sdk_version is not None:
        versions[sdk_package] = sdk_version
    return versions


def recorded_versions(manifest: Manifest, sdk_package: str) -> dict[str, str]:
    """Return the package versions a run recorded: the SDK's and its optional packages'."""
    return package_versions(sdk_package, manifest.sdk_version, manifest.extras)
