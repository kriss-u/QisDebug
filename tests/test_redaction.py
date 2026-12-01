"""Redaction: key names, value patterns, argv, and the s01 corpus entry end to end."""

from __future__ import annotations

import gzip
import json
from pathlib import Path

from _helpers import run_cli

from qisdebug.core.redact import REDACTED, Redactor

CORPUS = Path(__file__).resolve().parent.parent / "bench" / "patterns"
TOKEN = "0123456789abcdef" * 8


def test_secret_keys_are_redacted_whatever_they_hold() -> None:
    """Values under credential-like keys are replaced; other keys are scrubbed by pattern only."""
    redactor = Redactor()
    scrubbed = redactor.scrub(
        {"api_key": "short", "Token": 3, "name": "fine", "nested": [{"password": "x"}]}
    )
    assert scrubbed == {
        "api_key": REDACTED,
        "Token": REDACTED,
        "name": "fine",
        "nested": [{"password": REDACTED}],
    }


def test_value_patterns_are_scrubbed_inside_any_string() -> None:
    """Hex tokens, bearer headers, URL credentials and provider keys are found inside text."""
    redactor = Redactor(extra_patterns=[r"corp-[0-9]{6}"])
    text = redactor.scrub_text(
        f"tok {TOKEN} Authorization: Bearer abcdefghij12345 https://user:pw@host/x "
        f"sk-{'a' * 24} corp-123456 ok"
    )
    assert TOKEN not in text and "abcdefghij12345" not in text and "user:pw" not in text
    assert "sk-aaaa" not in text and "corp-123456" not in text
    assert text.endswith(" ok")


def test_generated_fields_are_kept() -> None:
    """Fields qisdebug generates (hashes, circuit bytes) are left intact."""
    redactor = Redactor()
    data = {"sha256": "f" * 64, "circuit_b64": "A" * 44, "label": "f" * 64}
    scrubbed = redactor.scrub(data, frozenset({"sha256", "circuit_b64"}))
    assert scrubbed["sha256"] == "f" * 64 and scrubbed["circuit_b64"] == "A" * 44
    assert scrubbed["label"] != "f" * 64


def test_argv_flags_are_redacted_in_both_forms() -> None:
    """--token value and --api-key=value are redacted; other arguments are pattern-scrubbed."""
    assert Redactor().scrub_argv(["--token", "abc", "--api-key=xyz", "--shots", "10", TOKEN]) == [
        "--token",
        REDACTED,
        f"--api-key={REDACTED}",
        "--shots",
        "10",
        "[REDACTED:hex-token]",
    ]


def test_s01_token_never_reaches_the_run_file(tmp_path: Path) -> None:
    """The token planted in argv, env and a flagged line is absent from every byte written."""
    run_dir = tmp_path / "runs"
    result = run_cli(
        ["run", "--dir", str(run_dir), "script.py", "--token", TOKEN],
        cwd=CORPUS / "s01_secrets",
        env={"QISKIT_IBM_TOKEN": TOKEN},
    )
    assert result.returncode == 0, result.stderr
    (path,) = run_dir.glob("*.qdrun")
    document = gzip.decompress(path.read_bytes()).decode("utf-8")
    assert TOKEN not in document
    assert json.loads(document)["manifest"]["argv"] == ["--token", REDACTED]
    assert TOKEN not in result.stderr


def test_run_ids_and_long_names_are_not_taken_for_ibm_cloud_keys() -> None:
    """Only a whole 44-character token with a random mix of cases and digits is a key."""
    redactor = Redactor()
    kept = [
        "2026-12-01T09-15-02-411-16_check_iqft_missing_swaps",
        "test_sampler_counts_record_reads_with_their_reg",
        "abcdefghijklmnopqrstuvwxyzabcdefghijklmnopqr",
    ]
    for text in kept:
        assert redactor.scrub_text(text) == text
    key = "Ab3dEfGh1jKlMnOpQrStUvWxYz0123456789_-abcdef"
    assert redactor.scrub_text(f"apikey: {key}") == "apikey: [REDACTED:ibm-cloud-key]"
    assert redactor.scrub_text(f"x{key}") == f"x{key}"
