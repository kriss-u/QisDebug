"""The SDK's own drawings of a circuit prefix: as an image (the window) or as text.

A long circuit is cut so that the part before the cursor stays readable:
the image shows the last ``IMAGE_WINDOW`` instructions, and the text
drawing its right end, with the wire labels kept.
"""

from __future__ import annotations

import base64

from pydantic import BaseModel

from . import locate, query
from .adapter import Skip
from .model import Run

IMAGE_WINDOW = 40
# A copied picture covers more of the circuit, wrapped into rows, but a
# circuit of thousands of gates would still be an unusable image.
COPY_WINDOW = 200
WIRE_CHARS = "─═┤┼├"


class Drawing(BaseModel):
    """The SDK's own drawing of a program prefix, as base64 PNG bytes or as text."""

    program: str
    upto_op: int
    png_b64: str | None = None
    text: str | None = None
    first_op: int = 0
    skipped: str | None = None


def _image(run: Run, program_id: str, upto: int | None, dark: bool, paste: bool) -> Drawing:
    """Draw the instructions before ``upto`` (all if None) as PNG, the last few of a long one.

    The window shows ``IMAGE_WINDOW`` of them; a picture to paste,
    ``COPY_WINDOW``.
    """
    analysis = query.analysis_of(run)
    resolved = locate.program_by_ref(analysis.index, program_id)
    length = len(analysis.index.resolved_ops(resolved)) if upto is None else upto
    view = Drawing(program=resolved, upto_op=length)
    circuit_b64 = locate.circuit_source(analysis.index, analysis.adapter, resolved, length)
    if circuit_b64 is None:
        return view.model_copy(update={"skipped": "no recorded circuit bytes hold this point"})
    start = max(0, length - (COPY_WINDOW if paste else IMAGE_WINDOW))
    image = analysis.adapter.draw(circuit_b64, length, dark, start, paste)
    if isinstance(image, Skip):
        return view.model_copy(update={"skipped": image.reason})
    encoded = base64.b64encode(image).decode("ascii")
    return view.model_copy(update={"png_b64": encoded, "first_op": start})


def drawing(run: Run, program_id: str, upto: int | None = None, dark: bool = False) -> Drawing:
    """Return the SDK's drawing of the instructions before the cursor (``upto``; all if None).

    At most the last ``IMAGE_WINDOW`` of them, so a long circuit stays
    readable; ``first_op`` says where the drawing starts.
    """
    return _image(run, program_id, upto, dark, paste=False)


def picture(run: Run, program_id: str, upto: int | None = None) -> Drawing:
    """Return a picture of the circuit up to the cursor to paste elsewhere (PNG, on white).

    It holds the last ``COPY_WINDOW`` instructions before the cursor, wrapped
    into rows; ``first_op`` says where it starts.
    """
    return _image(run, program_id, upto, dark=False, paste=True)


def drawing_text(run: Run, program_id: str, upto: int | None = None, width: int = 80) -> Drawing:
    """Return the SDK's text drawing of the instructions before the cursor, ``width`` wide.

    The drawing is unfolded and its right end (where the cursor is) shown,
    with the wire labels, so a long circuit is one block, not hundreds.
    """
    analysis = query.analysis_of(run)
    resolved = locate.program_by_ref(analysis.index, program_id)
    length = len(analysis.index.resolved_ops(resolved)) if upto is None else upto
    view = Drawing(program=resolved, upto_op=length)
    circuit_b64 = locate.circuit_source(analysis.index, analysis.adapter, resolved, length)
    if circuit_b64 is None:
        return view.model_copy(update={"skipped": "no recorded circuit bytes hold this point"})
    text = analysis.adapter.draw_text(circuit_b64, length)
    if isinstance(text, Skip):
        return view.model_copy(update={"skipped": text.reason})
    return view.model_copy(update={"text": right_end(text, width)})


def right_end(text: str, width: int) -> str:
    """Return an unfolded text drawing cut to its last ``width`` columns, wire labels kept.

    The cursor is at the drawing's right end, so that is the part to show;
    ``…`` marks where the cut is.
    """
    lines = text.splitlines()
    starts = [
        min((line.find(c) for c in WIRE_CHARS if c in line), default=-1) for line in lines
    ]
    label = max((s for s in starts if s > 0), default=0)
    room = max(width - label - 1, 10)
    if all(len(line) - label <= room for line in lines):
        return text
    return "\n".join(line[:label] + "…" + line[label:][-room:] for line in lines)
