"""Removing credentials from anything written to a run file or shown to a user.

Two layers apply to every value the run writer serializes:

1. **Key names.** A mapping value, keyword argument or ``--flag`` whose name
   looks like a credential (``token``, ``api_key``, ``password``, ...) is
   replaced by ``[REDACTED]``, whatever it contains.
2. **Value patterns.** Every string is scanned for things that look like
   credentials -- long hex tokens, IBM Cloud API keys, bearer headers,
   ``user:pass@`` in URLs and common provider key formats -- and each match is
   replaced by ``[REDACTED:<kind>]``. User patterns from
   ``Config.redact_patterns`` are applied the same way.

There is deliberately no switch to turn this off. The first line of defence
is not recording secrets at all (the recorder never stores environment
variables or object reprs); this module catches what slips through.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

REDACTED = "[REDACTED]"

SECRET_KEY = re.compile(
    r"(token|secret|password|passwd|api[_-]?key|apikey|credential|auth|bearer|private[_-]?key)",
    re.IGNORECASE,
)

# An IBM Cloud API key is a whole token of exactly 44 random base64url
# characters. Random keys mix cases and digits (fewer than 4 uppercase or
# lowercase, or no digit, happens about once in 1,500 keys, and a key under a
# credential-like name is redacted by name anyway); qisdebug's own
# run ids (one "T") and snake_case names (no uppercase) do not, and neither
# does a 44-character slice of a longer token.
_IBM_CLOUD_KEY = (
    r"(?<![A-Za-z0-9_-])"
    r"(?=(?:[a-z0-9_-]*[A-Z]){4})"
    r"(?=(?:[A-Z0-9_-]*[a-z]){4})"
    r"(?=[A-Za-z_-]*[0-9])"
    r"[A-Za-z0-9_-]{44}"
    r"(?![A-Za-z0-9_-])"
)

_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("bearer", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}")),
    ("url-credentials", re.compile(r"(?<=://)[^/\s:@]+:[^/\s@]+(?=@)")),
    ("aws-key", re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")),
    ("github-token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b")),
    ("api-key", re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b")),
    ("hex-token", re.compile(r"\b[0-9a-fA-F]{40,}\b")),
    ("ibm-cloud-key", re.compile(_IBM_CLOUD_KEY)),
)


class Redactor:
    """Applies key-name and value-pattern redaction to nested data."""

    def __init__(self, extra_patterns: Iterable[str] = ()) -> None:
        self._patterns = _PATTERNS + tuple(
            ("custom", re.compile(pattern)) for pattern in extra_patterns
        )

    def scrub_text(self, text: str) -> str:
        """Return ``text`` with every credential-looking substring replaced."""
        for kind, pattern in self._patterns:
            text = pattern.sub(f"[REDACTED:{kind}]", text)
        return text

    def scrub(self, value: Any, keep: frozenset[str] = frozenset()) -> Any:
        """Return a copy of ``value`` with redaction applied recursively.

        Values under a key in ``keep`` are copied unchanged. The run writer
        uses this for fields qisdebug generates itself (file hashes, base64
        circuit bytes), which value patterns would otherwise corrupt.
        """
        if isinstance(value, str):
            return self.scrub_text(value)
        if isinstance(value, dict):
            return {key: self._scrub_entry(key, item, keep) for key, item in value.items()}
        if isinstance(value, list):
            return [self.scrub(item, keep) for item in value]
        if isinstance(value, tuple):
            return tuple(self.scrub(item, keep) for item in value)
        return value

    def _scrub_entry(self, key: Any, item: Any, keep: frozenset[str]) -> Any:
        if isinstance(key, str):
            if key in keep:
                return item
            if SECRET_KEY.search(key) and item not in (None, ""):
                return REDACTED
        return self.scrub(item, keep)

    def scrub_argv(self, argv: list[str]) -> list[str]:
        """Redact credential-looking ``--flag value`` and ``--flag=value`` arguments."""
        result: list[str] = []
        hide_next = False
        for argument in argv:
            if hide_next:
                result.append(REDACTED)
                hide_next = False
                continue
            name, equals, _ = argument.partition("=")
            if argument.startswith("-") and SECRET_KEY.search(name):
                if equals:
                    result.append(f"{name}={REDACTED}")
                else:
                    result.append(argument)
                    hide_next = True
                continue
            result.append(self.scrub_text(argument))
        return result
