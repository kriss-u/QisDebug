"""The real window, driven through pywebview: opt in with QISDEBUG_TEST_GUI=1 (needs a display).

The page is opened on a recorded corpus run, then driven with
``evaluate_js``: the findings render, the finding's line is marked, the
stepping keys move the cursor, and the state and comparison panes fill.
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from _helpers import CORPUS, record_script

pytestmark = pytest.mark.skipif(
    os.environ.get("QISDEBUG_TEST_GUI") != "1" or importlib.util.find_spec("webview") is None,
    reason="opens a window: set QISDEBUG_TEST_GUI=1 on a machine with a display",
)

DRIVER = r"""
import json, sys, time
from pathlib import Path
import webview
from qisdebug.gui.bridge import Bridge
from qisdebug.gui.window import ASSETS

out = {}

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

def drive(window):
    wait(window, "document.querySelector('header') !== null && document.querySelector('.state-body') !== null")
    time.sleep(1.5)
    footer = "document.querySelector('footer').innerText"
    out["findings"] = window.evaluate_js("[...document.querySelectorAll('.finding .rule')].map(e => e.innerText)")
    out["finding_line"] = window.evaluate_js("document.querySelector('.line.finding-line')?.dataset.line")
    out["gates"] = window.evaluate_js("document.querySelectorAll('svg.circuit g.op').length")
    press(window, "Home")
    out["home"] = window.evaluate_js(footer)
    press(window, "ArrowRight")
    out["right"] = window.evaluate_js(footer)
    out["state"] = window.evaluate_js("document.querySelector('.state-body').innerText")
    click(window, ".tabs button", "Runs")
    click(window, ".runs button", "Compare")
    out["compare"] = window.evaluate_js("document.querySelector('.comparison')?.innerText")
    window.destroy()

window = webview.create_window("qisdebug test", url=str(ASSETS / "index.html"), js_api=Bridge(Path(sys.argv[1])))
webview.start(drive, window, private_mode=True)
print(json.dumps(out))
"""


def test_window_renders_and_steps(tmp_path: Path) -> None:
    """The p01 run opens on its R1 finding; keys step the cursor; Compare shows the diff."""
    runs = tmp_path / "runs"
    buggy = record_script("buggy.py", CORPUS / "p01_compose_not_inplace", runs)
    record_script("fixed.py", CORPUS / "p01_compose_not_inplace", runs)
    driven = subprocess.run(
        [sys.executable, "-c", DRIVER, str(buggy)],
        env={**os.environ, "MPLBACKEND": "Agg"},
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert driven.returncode == 0, driven.stderr
    seen = json.loads(driven.stdout.strip().splitlines()[-1])
    assert seen["findings"] == ["R1"]
    assert seen["finding_line"] == "16"
    assert seen["gates"] == 2
    assert "after 0 of 2 instructions" in seen["home"]
    assert "after 1 of 2 instructions" in seen["right"]
    assert "measures or resets" in seen["state"]
    assert "Finding gone: R1 buggy.py:16" in seen["compare"]
