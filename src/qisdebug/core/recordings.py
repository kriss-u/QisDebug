"""Identify recordings by their source and recorded behavior."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any, NamedTuple

from . import runfile
from .config import Config
from .errors import QisDebugError
from .model import Manifest, Run
from .redact import Redactor

STAGE_VARIABLE = "QISDEBUG_RECORDING_STAGE"
RESULT_VARIABLE = "QISDEBUG_RECORDING_RESULT"


class Saved(NamedTuple):
    """The saved file, and whether it was already in the history."""

    path: Path
    reused: bool = False


def _digest(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _normalize_ids(value: Any, known: dict[str, str]) -> Any:
    if isinstance(value, str):
        return known.get(value, value)
    if isinstance(value, list):
        return [_normalize_ids(item, known) for item in value]
    if isinstance(value, dict):
        return {known.get(key, key): _normalize_ids(item, known) for key, item in value.items()}
    return value


def _trace(run: Run) -> dict[str, Any]:
    return run.model_dump(
        mode="json",
        exclude={
            "manifest": {
                "analysis", "started", "ended", "exit_code",
                "recording_key", "recording_fingerprint",
            },
            "executions": {"__all__": {"duration"}},
            "transpiles": {"__all__": {"duration": True, "passes": {"__all__": {"duration"}}}},
            "findings": True,
            "ignored": True,
            "coverage": {"checks", "examined"},
        },
    )


def _baseline(config: Config) -> str | None:
    if config.baseline is None:
        return None
    try:
        with config.baseline.open("rb") as baseline:
            return hashlib.file_digest(baseline, "sha256").hexdigest()
    except OSError:
        return None


def identify(run: Run, name: str | None, config: Config, redactor: Redactor) -> None:
    """Record a fingerprint when this run has identifiable, unredacted inputs."""
    manifest = run.manifest
    if not manifest.script or not manifest.source_hashes:
        return
    if any("[REDACTED" in arg for arg in manifest.argv):
        return
    trace = _trace(run)
    if trace != redactor.scrub(trace, runfile.GENERATED_FIELDS):
        return
    keys = {
        item["id"]: f"{group}:{index}"
        for group in ("programs", "executions", "transpiles", "assertions")
        for index, item in enumerate(trace[group])
    }
    settings = config.model_dump(mode="json", exclude={"run_dir", "view"})
    manifest.recording_key = _digest([manifest.cwd, manifest.script, manifest.argv, name])
    manifest.recording_fingerprint = _digest(
        [_normalize_ids(trace, keys), settings, _baseline(config)]
    )


def _manifest(path: Path) -> Manifest | None:
    try:
        return runfile.read(path).manifest
    except (OSError, QisDebugError):
        return None


def _existing(directory: Path, key: str) -> tuple[Path, float] | None:
    """Find a run copied into a directory that has no index entry for it."""
    newest: Path | None = None
    newest_start = float("-inf")
    for path in directory.glob(f"*{runfile.SUFFIX}"):
        manifest = _manifest(path)
        if manifest and manifest.recording_key == key and manifest.started > newest_start:
            newest, newest_start = path, manifest.started
    return (newest, newest_start) if newest is not None else None


def _write_new(run: Run, path: Path, redactor: Redactor) -> Path:
    candidate = path
    number = 1
    while candidate.exists():
        candidate = path.with_name(f"{path.stem}-{number}{path.suffix}")
        number += 1
    return runfile.write(run, candidate, redactor)


def save(run: Run, path: Path, redactor: Redactor) -> Saved:
    """Save only changes from the latest recording of the same invocation."""
    key = run.manifest.recording_key
    if key is None or run.manifest.recording_fingerprint is None:
        return Saved(_write_new(run, path, redactor))
    path.parent.mkdir(parents=True, exist_ok=True)
    saved = None
    try:
        connection = sqlite3.connect(path.parent / ".recordings.sqlite3")
        with closing(connection), connection as index:
            index.execute("BEGIN IMMEDIATE")
            index.execute(
                "CREATE TABLE IF NOT EXISTS recordings "
                "(key TEXT PRIMARY KEY, name TEXT NOT NULL, started REAL NOT NULL)"
            )
            row = index.execute(
                "SELECT name, started FROM recordings WHERE key = ?", (key,)
            ).fetchone()
            prior = (path.with_name(row[0]), row[1]) if row else None
            if prior is None or not prior[0].is_file():
                prior = _existing(path.parent, key)
            if prior and (previous := _manifest(prior[0])) and (
                previous.recording_fingerprint, previous.exit_code
            ) == (run.manifest.recording_fingerprint, run.manifest.exit_code):
                index.execute("INSERT OR REPLACE INTO recordings VALUES (?, ?, ?)", (
                    key, prior[0].name, prior[1],
                ))
                return Saved(prior[0], reused=True)
            saved = _write_new(run, path, redactor)
            index.execute(
                "INSERT INTO recordings VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET name = excluded.name, started = excluded.started "
                "WHERE excluded.started >= recordings.started",
                (key, saved.name, run.manifest.started),
            )
            return Saved(saved)
    except sqlite3.Error:
        # History remains writable when the optional lookup cannot be opened.
        return Saved(saved or _write_new(run, path, redactor))
