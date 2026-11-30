"""The real window, driven through pywebview: opt in with QISDEBUG_TEST_GUI=1 (needs a display).

The page is opened on a recorded corpus run, then driven with
``evaluate_js``: the findings render, the finding's line is marked, the
stepping keys move the cursor, and the state and comparison panes fill.
"""

from __future__ import annotations

import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest
from _helpers import CORPUS, record_script, unanalysed_copy
from pydantic import BaseModel

pytestmark = pytest.mark.skipif(
    os.environ.get("QISDEBUG_TEST_GUI") != "1" or importlib.util.find_spec("webview") is None,
    reason="opens a window: set QISDEBUG_TEST_GUI=1 on a machine with a display",
)

DRIVER = r"""
import json, sys, time
from pathlib import Path
import webview
from qisdebug.core import clipboard
from qisdebug.gui.bridge import Bridge
from qisdebug.gui.window import ASSETS

out = {"copied": [], "images": []}
clipboard.copy = lambda text: out["copied"].append(text) or True
clipboard.copy_image = lambda png: out["images"].append(len(png)) or True

def wait(window, js, tries=100):
    for _ in range(tries):
        if window.evaluate_js(js):
            return
        time.sleep(0.2)

def press(window, key):
    window.evaluate_js(f"window.dispatchEvent(new KeyboardEvent('keydown', {{key: '{key}'}}))")
    time.sleep(0.8)

def click(window, selector, text):
    window.evaluate_js(
        f"[...document.querySelectorAll('{selector}')].find(b => b.innerText.startsWith('{text}'))?.click()"
    )
    time.sleep(1.5)

SELECT = '''(() => {
  const text = document.querySelector('.source [data-line="10"] .text');
  const range = document.createRange();
  range.selectNodeContents(text);
  getSelection().removeAllRanges();
  getSelection().addRange(range);
  const box = text.getBoundingClientRect();
  const at = (type, dx) => text.dispatchEvent(new MouseEvent(type, {bubbles: true, clientX: box.left + dx, clientY: box.top + 3}));
  at('mousedown', 2); at('mouseup', 60); at('click', 60);
  return text.innerText;
})()'''

RESIZE = '''(() => {
  const bar = document.querySelector('.splitter.cols');
  const before = document.querySelector('aside.left').getBoundingClientRect().width;
  const x = bar.getBoundingClientRect().left;
  const at = (type, dx) => bar.dispatchEvent(new PointerEvent(type, {bubbles: true, pointerId: 1, clientX: x + dx, clientY: 200}));
  at('pointerdown', 0); at('pointermove', 120); at('pointerup', 120);
  return [before];
})()'''

def drive(window):
    wait(window, "document.querySelector('.finding .rule') !== null && document.querySelector('.state-body') !== null")
    time.sleep(1.5)
    footer = "document.querySelector('footer').innerText"
    out["findings"] = window.evaluate_js("[...document.querySelectorAll('.finding .rule')].map(e => e.innerText)")
    out["finding_line"] = window.evaluate_js("document.querySelector('.line.finding-line')?.dataset.line")
    out["legend"] = window.evaluate_js("document.querySelector('.legend').innerText")
    out["shaded"] = window.evaluate_js("[...document.querySelectorAll('.line.finding-problem')].map(e => e.dataset.line)")
    out["gates"] = window.evaluate_js("document.querySelectorAll('svg.circuit g.op').length")
    press(window, "Home")
    out["home"] = window.evaluate_js(footer)
    out["pictures"] = []
    for label in ("Bloch", "Qiskit drawing", "Bloch"):
        click(window, ".state .tabs button", label)
        time.sleep(2)
        out["pictures"].append(window.evaluate_js("document.querySelector('.state-body img')?.src.slice(-80) || ''"))
    out["down"] = []
    for _ in range(4):
        press(window, "ArrowDown")
        out["down"].append(window.evaluate_js("document.querySelector('.line.cursor')?.dataset.line || document.querySelector('.line.finding-line')?.dataset.line"))
    window.evaluate_js("document.querySelector('.source .code').style.maxHeight = '80px'")
    press(window, "End")
    top = window.evaluate_js("document.querySelector('.source .code').scrollTop")
    press(window, "ArrowDown")
    press(window, "ArrowDown")
    out["scrolled"] = window.evaluate_js("document.querySelector('.source .code').scrollTop") - top
    window.evaluate_js("document.querySelector('.source .code').style.maxHeight = ''")
    press(window, "Home")
    press(window, "ArrowRight")
    out["right"] = window.evaluate_js(footer)
    out["state"] = window.evaluate_js("document.querySelector('.state-body').innerText")
    out["resized"] = window.evaluate_js(RESIZE)
    time.sleep(0.5)
    out["resized"].append(window.evaluate_js("document.querySelector('aside.left').getBoundingClientRect().width"))
    window.evaluate_js("document.querySelector('.splitter.cols').dispatchEvent(new MouseEvent('dblclick', {bubbles: true}))")
    time.sleep(0.5)
    out["resized"].append(window.evaluate_js("document.querySelector('aside.left').getBoundingClientRect().width"))
    before = window.evaluate_js(footer)
    out["selected"] = window.evaluate_js(SELECT)
    time.sleep(0.8)
    out["kept_cursor"] = window.evaluate_js(footer) == before
    for pane in (".circuit-head", ".state .tabs", ".finding.selected .finding-head"):
        window.evaluate_js(f"document.querySelector('{pane} .icon-button').click()")
        time.sleep(0.4)
    out["checked"] = window.evaluate_js("document.querySelectorAll('.icon-button.done').length")
    out["note"] = window.evaluate_js("document.querySelector('.note')?.innerText || ''")
    click(window, ".tabs button", "Runs")
    click(window, ".runs button", "Compare")
    out["compare"] = window.evaluate_js("document.querySelector('.comparison')?.innerText")
    window.destroy()

window = webview.create_window(
    "qisdebug test", url=str(ASSETS / "index.html"), js_api=Bridge(Path(sys.argv[1])), width=1440, height=900,
    text_select=True,
)
webview.start(drive, window, private_mode=True)
print(json.dumps(out))
"""


class Seen(BaseModel):
    """What the driver read off the page."""

    findings: list[str]
    finding_line: str | None
    shaded: list[str]
    legend: str
    resized: list[float]
    gates: int
    home: str
    pictures: list[str]
    scrolled: float
    down: list[str | None]
    right: str
    state: str
    compare: str | None
    copied: list[str]
    selected: str
    kept_cursor: bool
    note: str
    checked: int
    images: list[int]


def _drive(run: Path) -> Seen:
    """Open the window on ``run`` in a child process, drive it, and return what it showed."""
    driven = subprocess.run(
        [sys.executable, "-c", DRIVER, str(run)],
        env={**os.environ, "MPLBACKEND": "Agg"},
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert driven.returncode == 0, driven.stderr
    return Seen.model_validate_json(driven.stdout.strip().splitlines()[-1])


@pytest.mark.parametrize("analysed", [True, False], ids=["analysed", "unanalysed"])
def test_window_renders_and_steps(tmp_path: Path, analysed: bool) -> None:
    """The p01 run opens on its S1 finding (after analysing it if needed); keys step; Compare."""
    runs = tmp_path / "runs"
    buggy = record_script("buggy.py", CORPUS / "p01_compose_not_inplace", runs)
    record_script("fixed.py", CORPUS / "p01_compose_not_inplace", runs)
    if not analysed:
        buggy = unanalysed_copy(buggy, buggy.with_name("2000-01-01T00-00-00-000-buggy.qdrun"))
    seen = _drive(buggy)
    assert seen.findings == ["S1"]
    assert seen.finding_line == "16"
    assert seen.shaded == ["16"]
    assert "added gates" in seen.legend and "problem" in seen.legend
    before, dragged, reset = seen.resized
    assert abs(dragged - before - 120) < 3 and abs(reset - before) < 3
    assert seen.gates == 2
    assert "after 0 of 2 instructions" in seen.home
    bloch, drawing, bloch_again = seen.pictures
    assert bloch and drawing and bloch != drawing and bloch_again == bloch
    assert seen.down == ["10", "11", "16", "17"]
    assert "after 1 of 2 instructions" in seen.right
    assert seen.scrolled > 0
    assert "measures or resets" in seen.state
    assert "Finding gone: S1 buggy.py:16" in (seen.compare or "")
    # Each copy is its own bridge call on its own thread, so they finish in
    # any order; each pane's text must be there.
    assert seen.selected in seen.copied and seen.kept_cursor
    assert len(seen.images) == 1 and seen.images[0] > 1000
    assert any(text.startswith("State after 1 instruction") for text in seen.copied)
    assert any(text.startswith("PROBLEM S1 buggy.py:16") for text in seen.copied)
    assert seen.note.startswith("Copied")
    assert seen.checked >= 1
