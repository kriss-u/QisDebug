"""Python syntax highlighting for the source pane, one HTML string per line.

The lines come from :func:`qisdebug.core.query.source_file`, already
scrubbed. Every piece of text is HTML-escaped; the only markup added is
``<span class="...">`` with one of a few fixed class names the stylesheet
colours. Without Pygments the lines are returned escaped and uncoloured.
"""

from __future__ import annotations

import html
import importlib.util

CLASSES = (
    ("Comment", "c"),
    ("Literal.String", "s"),
    ("Literal.Number", "n"),
    ("Keyword", "k"),
    ("Name.Builtin", "b"),
    ("Name.Function", "f"),
    ("Name.Class", "f"),
    ("Name.Decorator", "d"),
    ("Operator", "o"),
)


def _css_class(token_type: object) -> str | None:
    name = str(token_type).removeprefix("Token.")
    for prefix, css in CLASSES:
        if name == prefix or name.startswith(prefix + "."):
            return css
    return None


def highlight(lines: list[str]) -> list[str]:
    """Return ``lines`` as escaped HTML, with Python tokens wrapped in classed spans."""
    if importlib.util.find_spec("pygments") is None:
        return [html.escape(line) for line in lines]
    from pygments import lex
    from pygments.lexers.python import PythonLexer

    out: list[str] = [""]
    for token_type, value in lex("\n".join(lines) + "\n", PythonLexer(stripnl=False)):
        css = _css_class(token_type)
        for i, piece in enumerate(value.split("\n")):
            if i:
                out.append("")
            if piece:
                text = html.escape(piece)
                out[-1] += f'<span class="{css}">{text}</span>' if css else text
    return out[: len(lines)]
