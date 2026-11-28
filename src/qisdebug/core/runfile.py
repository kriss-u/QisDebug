"""Reading and writing ``.qdrun`` files.

A run file is one gzip-compressed JSON document holding a :class:`~.model.Run`.
Writes go to a temporary name in the same directory and are then renamed, so
a reader never sees half a file; :func:`replace` uses the same mechanism to
update a run with its findings. Every write passes through redaction.
"""

from __future__ import annotations

import gzip
import json
import os
import tempfile
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from .errors import RunNotFoundError, RunSchemaError
from .model import SCHEMA_VERSION, Run
from .redact import Redactor

SUFFIX = ".qdrun"
READABLE_SCHEMAS = frozenset({SCHEMA_VERSION, SCHEMA_VERSION - 1} - {0})
GENERATED_FIELDS = frozenset(
    {"sha256", "circuit_b64", "input_b64", "output_b64", "reference_b64"}
)


def write(run: Run, path: Path, redactor: Redactor) -> Path:
    """Redact ``run`` and write it atomically to ``path``; return ``path``."""
    data = redactor.scrub(run.model_dump(mode="json", by_alias=True), GENERATED_FIELDS)
    payload = gzip.compress(json.dumps(data, separators=(",", ":")).encode("utf-8"), mtime=0)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(payload)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise
    return path


def replace(run: Run, path: Path, redactor: Redactor) -> Path:
    """Atomically replace the run at ``path`` with ``run`` (used to add findings)."""
    return write(run, path, redactor)


def read_raw(path: Path) -> dict[str, Any]:
    """Return the decompressed JSON document at ``path`` without validating it."""
    try:
        payload = path.read_bytes()
    except FileNotFoundError as error:
        raise RunNotFoundError(f"no run file at {path}") from error
    try:
        document = json.loads(gzip.decompress(payload))
    except (OSError, ValueError) as error:
        raise RunSchemaError(
            f"{path} is not a qisdebug 1.x run file (0.2 exports cannot be loaded)"
        ) from error
    if not isinstance(document, dict):
        raise RunSchemaError(f"{path} does not hold a run document")
    return document


def read(path: Path) -> Run:
    """Read and validate the run at ``path``."""
    document = read_raw(path)
    schema = document.get("schema")
    if schema not in READABLE_SCHEMAS:
        newer = isinstance(schema, int) and schema > SCHEMA_VERSION
        hint = "upgrade qisdebug to read it" if newer else "this release cannot read it"
        raise RunSchemaError(f"{path} uses run schema {schema!r}; {hint}")
    try:
        return Run.model_validate(document)
    except ValidationError as error:
        raise RunSchemaError(f"{path} is not a valid run file: {error}") from error


def dump_json(path: Path) -> str:
    """Return the run at ``path`` as indented JSON text, for inspection."""
    return json.dumps(read_raw(path), indent=2)


def latest(run_dir: Path) -> Path:
    """Return the most recently modified run file in ``run_dir``."""
    candidates = sorted(run_dir.glob(f"*{SUFFIX}"), key=lambda p: p.stat().st_mtime)
    if not candidates:
        raise RunNotFoundError(f"no run files in {run_dir}")
    return candidates[-1]
