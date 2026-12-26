"""Reading and writing ``.qdrun`` files.

A run file is one gzip-compressed JSON document holding a :class:`~.model.Run`.
Files of the previous schema are upgraded when read: schema 1 named checks
R1-R9, A1, A2, C1 and D1 and put findings in tiers A-D; schema 2 names them
by group (S structure, P pipeline, C results, E expectations).
Writes go to a temporary name in the same directory and are then renamed, so
a reader never sees half a file; :func:`replace` uses the same mechanism to
update a run with its findings. Every write passes through redaction.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from . import catalogue
from .errors import RunNotFoundError, RunSchemaError
from .model import SCHEMA_VERSION, Run
from .redact import Redactor

SUFFIX = ".qdrun"
# Schema 3 only added lineage kinds (``from_qasm_str`` and the like),
# schema 4 only the optional ``Read.creg`` and schema 5 only ``ignores`` and
# ``ignored``, so schema 2 to 4 files read as they are; schema 1 is upgraded
# by _upgrade_schema_1. Schema 8 only added the optional ``Register.ancilla``,
# ``Backend.noise_gates``, ``ExecItem.positional_binding`` and
# ``parameter_order``, and ``paulis``, ``comparisons`` and ``renames``, and
# schema 9 the optional ``ExecItem.observables_shape``, ``bindings_shape`` and
# ``precision``, and ``operator_bindings``, ``marginals`` and ``exports``, and
# schema 10 the optional ``Lineage.parameter_values``.
READABLE_SCHEMAS = frozenset({1, 2, 3, 4, 5, 6, 7, 8, 9, SCHEMA_VERSION})
SCHEMA_1_RULES = {
    "R1": "S1", "R2": "S2", "R3": "S3", "R4": "S4", "R5": "S5", "R6": "S6", "R7": "S7",
    "R8": "P1", "R9": "P2", "A1": "P3", "A2": "P4", "C1": "C1", "D1": "E1",
}
SCHEMA_1_TIERS = {"A": "pipeline", "B": "structure", "C": "results", "D": "expectations"}
GENERATED_FIELDS = frozenset(
    {
        "sha256", "circuit_b64", "input_b64", "output_b64", "reference_b64",
        "source_hashes", "recording_key", "recording_fingerprint",
    }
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


def _upgrade_schema_1(document: dict[str, Any]) -> dict[str, Any]:
    """Return a schema 1 run document with schema 2's check ids and finding groups."""

    def renamed(rule: str) -> str:
        return SCHEMA_1_RULES.get(rule, rule)

    findings = []
    for finding in document.get("findings", []):
        upgraded = dict(finding)
        old_rule = str(upgraded.get("rule", ""))
        upgraded["rule"] = renamed(old_rule)
        number = str(upgraded.get("id", "")).rpartition("-")[2]
        upgraded["id"] = f"{upgraded['rule']}-{number}" if number else upgraded["rule"]
        upgraded["group"] = SCHEMA_1_TIERS.get(str(upgraded.pop("tier", "B")), "structure")
        upgraded["title"] = catalogue.info(upgraded["rule"]).title
        findings.append(upgraded)
    coverage = dict(document.get("coverage", {}))
    coverage["checks"] = {renamed(k): v for k, v in coverage.get("checks", {}).items()}
    return {**document, "schema": SCHEMA_VERSION, "findings": findings, "coverage": coverage}


def read(path: Path) -> Run:
    """Read and validate the run at ``path``."""
    document = read_raw(path)
    schema = document.get("schema")
    if schema not in READABLE_SCHEMAS:
        newer = isinstance(schema, int) and schema > SCHEMA_VERSION
        hint = "upgrade qisdebug to read it" if newer else "this release cannot read it"
        raise RunSchemaError(f"{path} uses run schema {schema!r}; {hint}")
    if schema == 1:
        document = _upgrade_schema_1(document)
    try:
        return Run.model_validate(document)
    except ValidationError as error:
        raise RunSchemaError(f"{path} is not a valid run file: {error}") from error


def dump_json(path: Path) -> str:
    """Return the run at ``path`` as indented JSON text, for inspection."""
    return json.dumps(read_raw(path), indent=2)


def recent_paths(run_dir: Path) -> list[Path]:
    """List paths by modification time and name, newest first."""
    entries = []
    for path in run_dir.glob(f"*{SUFFIX}"):
        try:
            entries.append((path.stat().st_mtime_ns, path.name, path))
        except FileNotFoundError:
            continue
    return [path for _, _, path in sorted(entries, reverse=True)]


def latest(run_dir: Path) -> Path:
    """Return the most recently modified run file in ``run_dir``."""
    candidates = recent_paths(run_dir)
    if not candidates:
        raise RunNotFoundError(f"no run files in {run_dir}")
    return candidates[0]


BASELINES = "baselines"
RUN_DIR_HOME = ".qisdebug"


def baseline_file(run_dir: Path, script: Path | None = None, module: str | None = None) -> Path:
    """Return where the saved baseline of ``script`` (or of ``-m module``) lives in ``run_dir``.

    A script is keyed by its path inside the project, the directory that
    holds ``run_dir``'s ``.qisdebug`` (or ``run_dir``'s parent): two scripts
    with one name in different folders keep separate baselines,
    ``baselines/sub/main.qdrun`` and ``baselines/other/main.qdrun``. A
    script outside the project (a run directory shared between projects)
    is keyed by its whole path, a module by its name.
    """
    home = run_dir.resolve()
    root = home.parent.parent if home.parent.name == RUN_DIR_HOME else home.parent
    baselines = home / BASELINES
    if module is not None:
        return baselines / "_modules" / f"{module}{SUFFIX}"
    if script is None:
        raise ValueError("baseline_file needs a script or a module")
    resolved = script.resolve()
    if resolved.is_relative_to(root):
        return baselines / resolved.relative_to(root).with_suffix(SUFFIX)
    digest = hashlib.sha256(str(resolved).encode("utf-8")).hexdigest()[:12]
    return baselines / "_outside" / f"{resolved.stem}-{digest}{SUFFIX}"
