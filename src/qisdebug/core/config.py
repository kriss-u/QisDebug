"""Session configuration, validated with Pydantic.

A :class:`Config` is frozen. :meth:`Config.from_env` layers the
``QISDEBUG_*`` environment variables over explicit values, so a script run
with ``QISDEBUG=1`` can be configured without editing it.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

DEFAULT_RUN_DIR = Path(".qisdebug") / "runs"
SnapshotPolicy = Literal["all", "changed", "none"]


class Config(BaseModel):
    """Limits and switches for one recording session and its analysis."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    run_dir: Path = Field(
        default=DEFAULT_RUN_DIR,
        description="Directory run files are written to, relative to the working directory.",
    )
    analysis_timeout: float | None = Field(
        default=None, gt=0, description="Seconds before analysis stops; None means no limit."
    )
    max_sim_memory: int | None = Field(
        default=None,
        gt=0,
        description="Bytes exact simulation may use; None means a quarter of available memory.",
    )
    redact_patterns: tuple[str, ...] = Field(
        default=(), description="Extra regular expressions whose matches are redacted."
    )
    raise_on_assert: bool = Field(
        default=False, description="Raise when an assertion fails instead of only recording it."
    )
    include: tuple[str, ...] = Field(
        default=(), description="Path globs always treated as user code."
    )
    exclude: tuple[str, ...] = Field(
        default=(), description="Path globs never treated as user code."
    )
    transpile_snapshots: SnapshotPolicy = Field(
        default="changed", description="Which transpiler passes keep a circuit snapshot."
    )
    capture_property_set: SnapshotPolicy = Field(
        default="changed", description="Which transpiler passes record property-set changes."
    )
    baseline: Path | None = Field(
        default=None,
        description="A run file to compare this run with (check E2); it is read at analysis.",
    )
    view: Literal["gui", "tui"] | None = Field(
        default=None,
        description="Open the run in the window or the terminal view when recording ends.",
    )
    ignore_bounds: bool = Field(
        default=False,
        description="Run every check, even on SDK versions outside those it is known to work on.",
    )

    @classmethod
    def from_env(cls, base: Config | None = None) -> Config:
        """Return ``base`` (or the defaults) with ``QISDEBUG_*`` overrides applied."""
        values = (base or cls()).model_dump()
        run_dir = os.environ.get("QISDEBUG_DIR")
        if run_dir:
            values["run_dir"] = Path(run_dir)
        view = os.environ.get("QISDEBUG_VIEW")
        if view:
            values["view"] = view
        if os.environ.get("QISDEBUG_IGNORE_BOUNDS") == "1":
            values["ignore_bounds"] = True
        baseline = os.environ.get("QISDEBUG_BASELINE")
        if baseline:
            values["baseline"] = Path(baseline)
        for key, variable in (("include", "QISDEBUG_INCLUDE"), ("exclude", "QISDEBUG_EXCLUDE")):
            raw = os.environ.get(variable)
            if raw:
                values[key] = tuple(part for part in raw.split(os.pathsep) if part)
        return cls(**values)
