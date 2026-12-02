"""Run files: round trip, atomic writes, schema checks and dump output."""

from __future__ import annotations

import gzip
import json
import os
from pathlib import Path

import pytest

from qisdebug.core import runfile
from qisdebug.core.errors import RunNotFoundError, RunSchemaError
from qisdebug.core.model import SCHEMA_VERSION, Manifest, Op, Program, Run, SourceLoc
from qisdebug.core.redact import Redactor


def _run() -> Run:
    return Run(
        manifest=Manifest(qisdebug="test", python="3", sdk="fake", cwd="/", started=1.0),
        programs=[Program(id="p1", name="c", num_qubits=1, num_clbits=0)],
        ops=[
            Op(
                program="p1",
                index=0,
                name="h",
                qubits=[0],
                clbits=[],
                at=SourceLoc(file="s.py", line=3, function="f", sha256="ab" * 32),
            )
        ],
    )


def test_round_trip_keeps_every_field(tmp_path: Path) -> None:
    """A run written and read back is equal, and generated hashes are not redacted."""
    path = runfile.write(_run(), tmp_path / "a.qdrun", Redactor())
    loaded = runfile.read(path)
    assert loaded == _run()
    assert loaded.ops[0].at is not None and loaded.ops[0].at.sha256 == "ab" * 32


def test_write_is_atomic_and_leaves_no_temporary_files(tmp_path: Path) -> None:
    """Writing replaces the file in one step; no partial or temporary file remains."""
    target = tmp_path / "a.qdrun"
    runfile.write(_run(), target, Redactor())
    runfile.replace(_run().model_copy(update={"programs": []}), target, Redactor())
    assert [p.name for p in tmp_path.iterdir()] == ["a.qdrun"]
    assert runfile.read(target).programs == []


def test_newer_schema_and_0_2_exports_are_refused(tmp_path: Path) -> None:
    """A newer schema asks for an upgrade; a 0.2 JSON export is reported as unreadable."""
    newer = tmp_path / "newer.qdrun"
    newer.write_bytes(gzip.compress(json.dumps({"schema": 99}).encode()))
    with pytest.raises(RunSchemaError, match="upgrade"):
        runfile.read(newer)
    old = tmp_path / "old.json"
    old.write_text(json.dumps([{"circuit_id": "x", "events": []}]), encoding="utf-8")
    with pytest.raises(RunSchemaError, match="0.2"):
        runfile.read(old)
    with pytest.raises(RunNotFoundError):
        runfile.read(tmp_path / "missing.qdrun")


def test_dump_is_valid_json_and_latest_finds_the_newest(tmp_path: Path) -> None:
    """dump_json returns parseable JSON; latest() returns the most recent run."""
    first = runfile.write(_run(), tmp_path / "2.qdrun", Redactor())
    second = runfile.write(_run(), tmp_path / "1.qdrun", Redactor())
    os.utime(first, (1_000, 1_000))
    os.utime(second, (2_000, 2_000))
    assert json.loads(runfile.dump_json(first))["schema"] == SCHEMA_VERSION
    assert runfile.latest(tmp_path) == second


def test_latest_breaks_a_time_tie_by_name(tmp_path: Path) -> None:
    """Two runs written within one timestamp tick: the later name (recording time) wins."""
    earlier = runfile.write(_run(), tmp_path / "2026-01-01T10-00-00-000-a.qdrun", Redactor())
    later = runfile.write(_run(), tmp_path / "2026-01-01T10-00-00-500-a.qdrun", Redactor())
    for path in (later, earlier):
        os.utime(path, (1_000, 1_000))
    assert runfile.latest(tmp_path) == later


@pytest.mark.parametrize("schema", [3, 4, 5])
def test_schema_3_to_5_files_read_as_they_are(tmp_path: Path, schema: int) -> None:
    """Schemas 4 to 6 only added optional fields, so older files read unchanged."""
    document = _run().model_dump(mode="json", by_alias=True)
    document["schema"] = schema
    for added in ("ignores", "ignored", "state_reads"):
        document.pop(added)
    path = tmp_path / "older.qdrun"
    path.write_bytes(gzip.compress(json.dumps(document).encode("utf-8")))
    read = runfile.read(path)
    assert read.manifest == _run().manifest and read.ignores == [] and read.ignored == []
    assert read.state_reads == []


def test_schema_1_files_are_upgraded_on_read(tmp_path: Path) -> None:
    """A schema 1 run (R/A/D ids, tiers) reads back with group ids and groups."""
    document = _run().model_dump(mode="json", by_alias=True)
    document["schema"] = 1
    document["findings"] = [
        {"id": "R8-1", "rule": "R8", "severity": "problem", "tier": "A", "message": "stale"},
        {"id": "D1-2", "rule": "D1", "severity": "problem", "tier": "D", "message": "failed"},
    ]
    document["coverage"]["checks"] = {"R1": "ok", "A1": "skipped: noisy", "C1": "ok"}
    path = tmp_path / "old.qdrun"
    path.write_bytes(gzip.compress(json.dumps(document).encode("utf-8")))
    run = runfile.read(path)
    assert [(f.id, f.rule, f.group) for f in run.findings] == [
        ("P1-1", "P1", "pipeline"),
        ("E1-2", "E1", "expectations"),
    ]
    assert run.coverage.checks == {"S1": "ok", "P3": "skipped: noisy", "C1": "ok"}
