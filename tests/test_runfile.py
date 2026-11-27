"""Run files: round trip, atomic writes, schema checks and dump output."""

from __future__ import annotations

import gzip
import json
from pathlib import Path

import pytest

from qisdebug.core import runfile
from qisdebug.core.errors import RunNotFoundError, RunSchemaError
from qisdebug.core.model import Manifest, Op, Program, Run, SourceLoc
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
    first = runfile.write(_run(), tmp_path / "1.qdrun", Redactor())
    second = runfile.write(_run(), tmp_path / "2.qdrun", Redactor())
    first.touch()
    second.touch()
    assert json.loads(runfile.dump_json(first))["schema"] == 1
    assert runfile.latest(tmp_path) == second
