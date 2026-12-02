"""``# qisdebug: ignore`` comments: finding them in source, and matching findings to them.

A comment ``# qisdebug: ignore[S10]`` on a statement silences check S10 for
findings on that statement; ``# qisdebug: ignore[S10, C1]`` silences both,
and a bare ``# qisdebug: ignore`` silences every check there. The comment
covers every line of the statement it ends or sits inside, so a call split
over several lines can carry it on any of them.

Comments are read when the recorder first sees a file, the moment it hashes
it, so they match the code that ran even if the file is edited before the
analysis. Only line numbers and rule ids reach the run file, never the
comment's text. Silenced findings are not dropped: the analyzer keeps them
in the run's ``ignored`` list and every view counts them.
"""

from __future__ import annotations

import io
import re
import tokenize
from collections.abc import Iterable

from .model import Finding, IgnoreComment

PRAGMA = re.compile(r"#\s*qisdebug:\s*ignore\b(\[[^\]]*\])?")
RULE_ID = re.compile(r"[A-Z]\d{1,3}")
LAYOUT_TOKENS = frozenset(
    {
        tokenize.COMMENT,
        tokenize.NL,
        tokenize.NEWLINE,
        tokenize.INDENT,
        tokenize.DEDENT,
        tokenize.ENCODING,
        tokenize.ENDMARKER,
    }
)


def parse(comment: str) -> list[str] | None:
    """Return the rule ids a comment silences, ``[]`` for all of them, or None if it is no pragma.

    A bracket that names no valid rule id (``ignore[typo]``) silences
    nothing, rather than everything.
    """
    match = PRAGMA.search(comment)
    if match is None:
        return None
    bracket = match.group(1)
    if bracket is None:
        return []
    named = [part.strip().upper() for part in bracket[1:-1].split(",")]
    rules = sorted({rule for rule in named if RULE_ID.fullmatch(rule)})
    return rules or None


def scan(source: bytes, file: str) -> list[IgnoreComment]:
    """Return the ignore comments in ``source``, a Python file shown as ``file``.

    A comment on a line of its own belongs to no statement and is skipped.
    A file that does not tokenize keeps the comments found before the error.
    """
    found: list[IgnoreComment] = []
    first: int | None = None
    pending: list[list[str]] = []
    try:
        for token in tokenize.tokenize(io.BytesIO(source).readline):
            if token.type == tokenize.COMMENT and first is not None:
                rules = parse(token.string)
                if rules is not None:
                    pending.append(rules)
            elif token.type == tokenize.NEWLINE:
                if first is not None:
                    last = token.start[0]
                    found.extend(
                        IgnoreComment(file=file, first=first, last=last, rules=rules)
                        for rules in pending
                    )
                first, pending = None, []
            elif token.type not in LAYOUT_TOKENS and first is None:
                first = token.start[0]
    except (tokenize.TokenError, SyntaxError):
        pass
    return found


def silenced(finding: Finding, comments: Iterable[IgnoreComment]) -> bool:
    """Return whether an ignore comment on the finding's line silences it."""
    at = finding.at
    if at is None:
        return False
    return any(
        comment.file == at.file
        and comment.first <= at.line <= comment.last
        and (not comment.rules or finding.rule in comment.rules)
        for comment in comments
    )
