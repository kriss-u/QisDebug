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
from _helpers import CORPUS, record_script, unanalysed_copy
from pydantic import BaseModel

from qisdebug.gui.bridge import Bridge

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

def wait_for_color_mode(mode):
    path = Path(sys.argv[1]).parent.parent / "color-mode"
    for _ in range(100):
        if path.exists() and path.read_text(encoding="utf-8").strip() == mode:
            return
        time.sleep(0.05)
    raise AssertionError(f"Color mode {mode} was not saved")

def choose_color_mode(window, mode):
    if mode == "dark":
        press_choice(window, "#color-mode", "End")
        wait(window, "document.querySelector('#color-mode').getAttribute('aria-expanded') === 'true'")
        press_choice(window, "#color-mode", "Enter")
    else:
        window.evaluate_js("document.querySelector('#color-mode').click()")
        window.evaluate_js(f'''[...document.querySelectorAll('.color-mode [role=option]')]
            .find(option => option.querySelector('.choice-value').textContent.toLowerCase() === '{mode}').click()''')
    wait_for_color_mode(mode)

def press_choice(window, selector, key):
    window.evaluate_js(f'''document.querySelector('{selector}').dispatchEvent(
        new KeyboardEvent('keydown', {{key: '{key}', bubbles: true, cancelable: true}}))''')

def press(window, key):
    window.evaluate_js(f"window.dispatchEvent(new KeyboardEvent('keydown', {{key: '{key}'}}))")
    time.sleep(0.8)

def click(window, selector, text):
    window.evaluate_js(
        f"[...document.querySelectorAll('{selector}')].find(b => b.innerText.startsWith('{text}'))?.click()"
    )
    time.sleep(1.5)

SELECT = '''((first, after) => {
  const code = document.querySelector('.source .code');
  const line = (number) => code.querySelector(`[data-line="${number}"] .text`);
  const text = line(first);
  const range = document.createRange();
  range.setStart(text, 0);
  range.setEnd(line(after), 0);
  getSelection().removeAllRanges();
  getSelection().addRange(range);
  const box = text.getBoundingClientRect();
  const at = (type, dx) => text.dispatchEvent(new MouseEvent(type, {bubbles: true, clientX: box.left + dx, clientY: box.top + 3}));
  at('mousedown', 2); at('mouseup', 60); at('click', 60);
  return Array.from({ length: after - first }, (_, i) => line(first + i).textContent).join("\\n");
})'''

RESIZE = '''(() => {
  const bar = document.querySelector('.splitter.cols');
  const before = document.querySelector('aside.left').getBoundingClientRect().width;
  const x = bar.getBoundingClientRect().left;
  const at = (type, dx) => bar.dispatchEvent(new PointerEvent(type, {bubbles: true, pointerId: 1, clientX: x + dx, clientY: 200}));
  at('pointerdown', 0); at('pointermove', 120); at('pointerup', 120);
  return [before];
})()'''

def drive(window):
    wait(window, "document.querySelector('.finding .check-id') !== null && document.querySelector('.state-body') !== null")
    time.sleep(1.5)
    progress = "document.querySelector('.state-body > p').innerText"
    out["findings"] = window.evaluate_js("[...document.querySelectorAll('.finding .check-id')].map(e => e.innerText)")
    out["finding_line"] = window.evaluate_js("document.querySelector('.line.finding-line')?.dataset.line")
    out["source_header"] = window.evaluate_js("document.querySelector('.source-head strong').innerText")
    finding_link = "document.querySelector('.finding-meta .location-action')"
    out["finding_location"] = window.evaluate_js(f"{finding_link}.innerText.trim()")
    out["finding_severity"] = window.evaluate_js("document.querySelector('.finding-severity').innerText")
    out["next_step_weights"] = window.evaluate_js(
        "[...document.querySelectorAll('.finding .next-step, .finding .next-step code')].map(el => getComputedStyle(el).fontWeight)"
    )
    out["has_footer"] = window.evaluate_js("!!document.querySelector('footer')")
    out["circuit_names"] = window.evaluate_js(
        "[...document.querySelectorAll('.circuit-head [role=option] .choice-value')].map(o => o.textContent)"
    )
    press_choice(window, "#circuit-select", "ArrowDown")
    wait(window, "!document.querySelector('#circuit-select-options').hidden")
    press_choice(window, "#circuit-select", "Escape")
    out["circuit_menu_dismissed"] = window.evaluate_js("document.querySelector('#circuit-select-options').hidden")
    out["source_markers"] = window.evaluate_js(r'''[
        !!document.querySelector('[data-line="10"] .number .source-marker.instruction'),
        !!document.querySelector('[data-line="17"] .number .source-marker.measurement'),
        !document.querySelector('.source .gate-preview'),
        document.querySelector('.source-content + .source-key')?.textContent.includes('Measurement') === true,
        [...document.querySelectorAll('.source-marker.measurement')].every(marker =>
            getComputedStyle(marker).paddingLeft === '0px' && marker.getBoundingClientRect().width === 14)
    ]''')
    out["gutter_aligned"] = window.evaluate_js('''(() => {
        const offsets = (number) => {
            const cell = document.querySelector(`[data-line="${number}"] .number`);
            const gutter = cell.getBoundingClientRect();
            const digit = cell.querySelector("span:last-of-type").getBoundingClientRect();
            return [digit.top - gutter.top, gutter.right - digit.right, gutter.height];
        };
        const active = offsets(10);
        return offsets(12).every((value, i) => Math.abs(value - active[i]) < 0.1);
    })()''')
    window.evaluate_js("document.querySelector('.finding-toggle').click()")
    out["finding_collapsed"] = window.evaluate_js("document.querySelector('.finding-toggle').getAttribute('aria-expanded') === 'false'")
    window.evaluate_js('''(() => {
        const code = document.querySelector('.source .code');
        code.style.maxHeight = '80px';
        code.scrollTop = 0;
    })()''')
    finding_visible = '''(() => {
        const code = document.querySelector('.source .code').getBoundingClientRect();
        const row = document.querySelector('.line.finding-line').getBoundingClientRect();
        return row.top >= code.top && row.bottom <= code.bottom;
    })()'''
    offscreen = not window.evaluate_js(finding_visible)
    window.evaluate_js(f"{finding_link}.click()")
    wait(window, finding_visible)
    out["finding_jump"] = offscreen and window.evaluate_js(finding_visible) and window.evaluate_js(
        "document.querySelector('.finding-toggle').getAttribute('aria-expanded') === 'false'"
    )
    window.evaluate_js("document.querySelector('.source .code').style.maxHeight = ''")
    window.evaluate_js("document.querySelector('.finding-toggle').click()")
    window.evaluate_js("document.querySelector('.shortcut-help').click()")
    out["shortcuts"] = window.evaluate_js("document.querySelector('.shortcut-dialog').open && document.querySelector('.shortcut-dialog').innerText")
    window.evaluate_js("document.querySelector('.shortcut-close').click()")
    window.evaluate_js("document.querySelector('svg.circuit g.op').dispatchEvent(new MouseEvent('mouseenter'))")
    wait(window, "!!document.querySelector('.line.gate-hover')")
    out["hovered_line"] = window.evaluate_js("document.querySelector('.line.gate-hover')?.dataset.line")
    window.evaluate_js("document.querySelector('svg.circuit g.op').dispatchEvent(new MouseEvent('mouseleave'))")
    out["gates"] = window.evaluate_js("document.querySelectorAll('svg.circuit g.op').length")
    window.evaluate_js("document.querySelector('[data-line=\"19\"] .text').style.minWidth = '2000px'")
    window.evaluate_js("document.querySelector('[data-line=\"10\"] .number-action').click()")
    wait(window, "document.querySelector('.line.cursor')?.dataset.line === '10'")
    wait(window, f"{progress}.startsWith('After 1 instruction')")
    out["gate_progress"] = window.evaluate_js(progress)
    out["cursor_fills_rows"] = window.evaluate_js('''(() => {
        const code = document.querySelector('.source .code');
        const row = code.querySelector('[data-line="10"].cursor');
        return code.scrollWidth > code.clientWidth && !!row && row.offsetWidth === code.scrollWidth;
    })()''')
    out["shaded"] = window.evaluate_js("[...document.querySelectorAll('.line.finding-problem')].map(e => e.dataset.line)")
    out["finding_line_selection"] = window.evaluate_js('''(() => {
        const line = document.querySelector('.line.finding-line');
        const row = getComputedStyle(line);
        const number = getComputedStyle(line.querySelector('.number'));
        return row.outlineStyle === "none" && row.backgroundColor !== number.backgroundColor;
    })()''')
    window.evaluate_js("document.querySelector('[data-line=\"16\"] .number').click()")
    wait(window, "document.querySelector('.line.cursor')?.dataset.line === '16'")
    press(window, "Home")
    wait(window, f"{progress}.startsWith('After 0 instructions')")
    out["home"] = window.evaluate_js(progress)
    click(window, ".state .tabs button", "Amplitudes")
    wait(window, "!!document.querySelector('.amplitudes tbody td:nth-child(3)')")
    out["initial_phase"] = window.evaluate_js("document.querySelector('.amplitudes tbody td:nth-child(3)').textContent.trim()")
    choose_color_mode(window, "light")
    wait(window, "getComputedStyle(document.documentElement).colorScheme === 'light'")
    out["pictures"] = []
    for label in ("Bloch", "Qiskit drawing", "Bloch"):
        click(window, ".state .tabs button", label)
        wait(window, "!!document.querySelector('.state-body img')")
        out["pictures"].append(window.evaluate_js("document.querySelector('.state-body img')?.src.slice(-80) || ''"))
    out["colors"] = []
    picture = "document.querySelector('.state-body img')?.src"
    for mode in ("light", "dark", "system"):
        choose_color_mode(window, mode)
        expected = (
            "matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'"
            if mode == "system" else repr(mode)
        )
        wait(window, f"getComputedStyle(document.documentElement).colorScheme === ({expected}) && !!({picture})")
        out["colors"].append(window.evaluate_js("getComputedStyle(document.documentElement).colorScheme"))
        if mode != "system":
            out["pictures"].append(window.evaluate_js(f"{picture} || ''"))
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
    wait(window, f"{progress}.startsWith('After 0 instructions')")
    click(window, ".state .tabs button", "Probabilities")
    press(window, "ArrowRight")
    wait(window, "!!document.querySelector('.conditional-outcome .bars')")
    out["right"] = window.evaluate_js(progress)
    out["state"] = window.evaluate_js("document.querySelector('.state-body').innerText")
    out["has_outcome_selector"] = window.evaluate_js("!!document.querySelector('.state select')")
    click(window, ".state .tabs button", "Amplitudes")
    out["conditional_state"] = window.evaluate_js("document.querySelector('.state-body').innerText")
    press(window, "End")
    wait(window, "document.querySelector('.conditional-state')?.innerText.includes('All qubits')")
    click(window, ".state .tabs button", "Bloch")
    out["measured_notice"] = window.evaluate_js("document.querySelector('.state-body').innerText")
    click(window, ".state .tabs button", "Probabilities")
    press(window, "ArrowLeft")
    out["resized"] = window.evaluate_js(RESIZE)
    time.sleep(0.5)
    out["resized"].append(window.evaluate_js("document.querySelector('aside.left').getBoundingClientRect().width"))
    window.evaluate_js("document.querySelector('.splitter.cols').dispatchEvent(new MouseEvent('dblclick', {bubbles: true}))")
    time.sleep(0.5)
    out["resized"].append(window.evaluate_js("document.querySelector('aside.left').getBoundingClientRect().width"))
    before = window.evaluate_js(progress)
    out["selected"] = window.evaluate_js(f"{SELECT}(10, 11)")
    time.sleep(0.8)
    out["kept_cursor"] = window.evaluate_js(progress) == before
    out["selected_block"] = window.evaluate_js(f"{SELECT}(12, 16)")
    wait(window, "document.querySelectorAll('.line.selected-text').length === 4")
    out["painted_lines"] = window.evaluate_js(
        "[...document.querySelectorAll('.line.selected-text')].map(line => Number(line.dataset.line))"
    )
    out["selection_fills_rows"] = window.evaluate_js('''[...document.querySelectorAll('.line.selected-text')].every(line =>
        parseFloat(line.style.getPropertyValue('--selection-gutter')) === line.querySelector('.number').offsetWidth
            && line.style.getPropertyValue('--selection-start') === '0px'
            && line.style.getPropertyValue('--selection-end') === line.style.getPropertyValue('--selection-width')
            && Math.abs(parseFloat(line.style.getPropertyValue('--selection-width'))
                    + line.querySelector('.number').offsetWidth - line.closest('.code').scrollWidth) < 1
    )''')
    wait(window, "!!document.querySelector('.state .tabs .icon-button:not(:disabled)')")
    for pane in (".circuit-head", ".state .tabs", ".finding.selected .finding-head"):
        window.evaluate_js(f"document.querySelector('{pane} .icon-button').click()")
        time.sleep(0.4)
    out["checked"] = window.evaluate_js("document.querySelectorAll('.icon-button.done').length")
    out["note"] = window.evaluate_js("document.querySelector('.note')?.innerText || ''")
    click(window, ".tabs button", "Coverage")
    out["structure_rules"] = window.evaluate_js(
        "[...document.querySelectorAll('.coverage .checks:first-of-type .rule')].map(rule => rule.innerText)"
    )
    window.evaluate_js(
        "[...document.querySelectorAll('.check-head')].find(row => row.querySelector('.rule').textContent === 'S1').click()"
    )
    wait(window, "!!document.querySelector('.check.open .location-action')")
    out["coverage_action"] = window.evaluate_js("document.querySelector('.check.open .location-action').innerText")
    click(window, ".tabs button", "Runs")
    out["baseline_action"] = window.evaluate_js("document.querySelector('.run-baseline').innerText")
    click(window, ".runs button", "Compare")
    wait(window, "!!document.querySelector('.comparison')")
    out["compare"] = window.evaluate_js("document.querySelector('.comparison')?.innerText")

def check_window(window):
    try:
        drive(window)
    except Exception as error:
        out["driver_error"] = str(error)
    finally:
        window.destroy()

window = webview.create_window(
    "qisdebug test", url=str(ASSETS / "index.html"), js_api=Bridge(Path(sys.argv[1])), width=1440, height=900,
    text_select=True,
)
webview.start(check_window, window, private_mode=True)
if "driver_error" in out:
    raise RuntimeError(out["driver_error"])
print(json.dumps(out))
"""

REGISTER_DRIVER = r"""
import json
import sys
import time
from pathlib import Path

import webview
from qisdebug.gui.bridge import Bridge
from qisdebug.gui.window import ASSETS

run = Path(sys.argv[1])
window = webview.create_window("QisDebug registers", str(ASSETS / "index.html"), js_api=Bridge(run))

def read():
    try:
        wait("document.querySelectorAll('.measure-index').length === 3")
        window.evaluate_js("window.dispatchEvent(new KeyboardEvent('keydown', {key:'Home'}))")
        wait("!!document.querySelector('.marginal')")
        probabilities = window.evaluate_js(r'''({
            basis: [...document.querySelectorAll('.basis-order .qubit-reference')].map(wire => wire.getAttribute('aria-label')),
            marginals: [...document.querySelectorAll('.marginal')].map(wire => wire.title),
        })''')
        window.evaluate_js("[...document.querySelectorAll('.state .tabs button')].find(b => b.textContent === 'Amplitudes').click()")
        wait("!!document.querySelector('.amplitudes')")
        print(json.dumps(window.evaluate_js(r'''({
            labels: [...document.querySelectorAll('.wire-label-q')].map(wire => [
                wire.querySelector("title").textContent,
                wire.querySelector("tspan").textContent,
            ]),
            buses: [...document.querySelectorAll('.classical-bus')].map(bus => bus.querySelectorAll('line').length),
            destinations: [...document.querySelectorAll('.op:has(.measure-index)')].map(op => [
                op.querySelector('.measure-index').textContent,
                op.querySelector('title').textContent.split('\n')[0],
            ]),
            square_gates: [...document.querySelectorAll('rect.gate')].every(gate => !gate.hasAttribute('rx')),
            amplitude_order: [...document.querySelectorAll('.basis-order .qubit-reference')].map(wire => wire.getAttribute('aria-label')),
        })''') | probabilities), flush=True)
    finally:
        window.destroy()

def wait(js):
    for _ in range(100):
        if window.evaluate_js(js):
            return
        time.sleep(0.1)
    raise RuntimeError(js)

webview.start(read, private_mode=True)
"""


FOLD_DRIVER = r"""
import json
import sys
import time
from pathlib import Path

import webview
from qisdebug.gui.bridge import Bridge
from qisdebug.gui.window import ASSETS

window = webview.create_window("QisDebug folding", str(ASSETS / "index.html"), js_api=Bridge(Path(sys.argv[1])))

def wait(js):
    for _ in range(100):
        if window.evaluate_js(js):
            return
        time.sleep(0.05)
    raise RuntimeError(js)

def press(key, upto):
    window.evaluate_js(f"window.dispatchEvent(new KeyboardEvent('keydown', {{key: '{key}'}}))")
    wait(f"/^After {upto} instructions?\\b/.test(document.querySelector('.state-body > p')?.innerText)")

def toggle(name):
    window.evaluate_js(f'''[...document.querySelectorAll('.group-bar')]
        .find(bar => bar.querySelector('title').textContent.endsWith('{name}'))
        .dispatchEvent(new MouseEvent('click', {{bubbles: true}}))''')

def click_fold(toolbar, label):
    control = f"document.querySelector('{toolbar} .fold-all:enabled')"
    wait(f"{control}?.textContent === '{label}'")
    window.evaluate_js(f"{control}.click()")

def drive():
    try:
        wait("document.querySelectorAll('.group-bar').length === 4")
        press("Home", 0)
        for upto in (1, 2, 3):
            press("ArrowRight", upto)
        toggle("oracle")
        wait('''(() => {
            const box = document.querySelector('.collapsed-group rect');
            const cursor = document.querySelector('.cursor-line');
            return box && Number(cursor.getAttribute('x1')) ===
                Number(box.getAttribute('x')) + Number(box.getAttribute('width')) + 3;
        })()''')
        press("ArrowRight", 5)
        toggle("diffuser")
        wait("document.querySelectorAll('.collapsed-group').length === 2")
        for key, upto in (
            ("Left", 4), ("Right", 13), ("Right", 14), ("Left", 13),
            ("Left", 4), ("Left", 2), ("Left", 1), ("Right", 2), ("Right", 4),
        ):
            press("Arrow" + key, upto)
        toggle("oracle")
        wait("document.querySelectorAll('.collapsed-group').length === 1")
        press("ArrowLeft", 3)
        press("F", 3)
        wait("document.querySelectorAll('.collapsed-group').length === 4")
        press("ArrowRight", 13)
        press("F", 13)
        wait("document.querySelectorAll('.collapsed-group').length === 0")
        click_fold(".circuit-head", "Fold all")
        wait("document.querySelectorAll('.collapsed-group').length === 4")
        window.evaluate_js("document.querySelector('.circuit-head .enlarge').click()")
        click_fold(".overlay-head", "Unfold all")
        wait("document.querySelectorAll('.overlay .collapsed-group').length === 0")
        press("Escape", 13)
        wait("document.querySelector('.circuit-head .fold-all').textContent === 'Fold all'")
        print(json.dumps({"stepped": True}), flush=True)
    finally:
        window.destroy()

webview.start(drive, private_mode=True)
"""


SOURCE_TABS_DRIVER = r"""
import sys
import time
from pathlib import Path

import webview
from qisdebug.gui.bridge import Bridge
from qisdebug.gui.window import ASSETS

window = webview.create_window(
    "QisDebug source files", str(ASSETS / "index.html"), js_api=Bridge(Path(sys.argv[1])), width=1000,
)

def wait(js):
    for _ in range(100):
        if window.evaluate_js(js):
            return
        time.sleep(0.05)
    raise RuntimeError(js)

def drive():
    try:
        bar = "document.querySelector('.source-tabs')"
        active = f"{bar}.querySelector('[aria-selected=true]')"
        code = "document.querySelector('#source-content .code')?.innerText"
        wait(f"{bar}?.children.length === 9 && !!({code})")
        window.evaluate_js("window.dispatchEvent(new KeyboardEvent('keydown', {key:'Home'}))")
        wait(f"{active}.textContent.trim() === 'main.py' && {code}?.includes('QuantumCircuit')")
        for mode in ("light", "dark"):
            window.evaluate_js(f"document.documentElement.dataset.color = '{mode}'")
            wait(f'''(() => {{
                const selected = getComputedStyle({active});
                const inactive = getComputedStyle({bar}.children[1]);
                const editor = getComputedStyle(document.querySelector('.source'));
                return inactive.borderStyle === 'solid' && inactive.borderTopWidth === '1px'
                    && selected.backgroundColor === editor.backgroundColor
                    && selected.backgroundColor !== inactive.backgroundColor;
            }})()''')
        window.evaluate_js(f"{active}.focus()")
        window.evaluate_js("document.activeElement.dispatchEvent(new KeyboardEvent('keydown', {key:'End', bubbles:true}))")
        wait(f"{active}.textContent.trim() === 'operation_piece_7.py' && {code}?.includes('qc.x(0)')")
        wait(f"{bar}.scrollLeft > 0 && {active}.getBoundingClientRect().right <= {bar}.getBoundingClientRect().right + 1")
        wait("document.querySelector('.state-body > p').innerText.startsWith('After 0 instructions')")
        window.evaluate_js(f"{bar}.children[7].click()")
        wait(f"{active}.textContent.trim() === 'operation_piece_6.py'")
        window.evaluate_js("window.dispatchEvent(new KeyboardEvent('keydown', {key:'Home'}))")
        wait(f"{active}.textContent.trim() === 'main.py' && {bar}.scrollLeft === 0")
        print("source tabs verified", flush=True)
    finally:
        window.destroy()

webview.start(drive, private_mode=True)
"""


PROBABILITY_DRIVER = r"""
import json
import sys
import time
from pathlib import Path

import webview
from qisdebug.gui.bridge import Bridge
from qisdebug.gui.window import ASSETS

window = webview.create_window(
    "QisDebug probabilities", str(ASSETS / "index.html"), js_api=Bridge(Path(sys.argv[1])),
)
MODES = ("light", "dark")

def wait(selector):
    for _ in range(100):
        if window.evaluate_js(f"!!document.querySelector({selector!r})"):
            return
        time.sleep(0.05)
    raise AssertionError(selector)

def colors(mode, selectors):
    return window.evaluate_js(f'''(() => {{
        document.documentElement.dataset.color = {mode!r};
        return {json.dumps(selectors)}.map(selector =>
            getComputedStyle(document.querySelector(selector)).backgroundColor);
    }})()''')

def drive():
    try:
        wait("svg.circuit g.op")
        window.evaluate_js("window.dispatchEvent(new KeyboardEvent('keydown', {key:'Home'}))")
        current_bar = ".state-body > .bars .bar"
        wait(current_bar)
        current = {mode: colors(mode, [current_bar]) for mode in MODES}
        window.evaluate_js("window.dispatchEvent(new KeyboardEvent('keydown', {key:'ArrowRight'}))")
        wait(".conditional-state .bar")
        sections = [
            ".measurement-histogram .bar", ".conditional-state .bar",
            ".conditional-state .marginal-fill",
        ]
        print(json.dumps([current[mode] + colors(mode, sections) for mode in MODES]), flush=True)
    finally:
        window.destroy()

webview.start(drive, private_mode=True)
"""


CIRCUIT_COMPARE_DRIVER = r"""
import json
import sys
import time
from pathlib import Path

import webview
from qisdebug.gui.bridge import Bridge
from qisdebug.gui.window import ASSETS

window = webview.create_window(
    "QisDebug circuit picker", str(ASSETS / "index.html"),
    js_api=Bridge(Path(sys.argv[1])), width=1280, height=850,
)

def wait(js):
    for _ in range(100):
        if window.evaluate_js(js):
            return
        time.sleep(0.08)
    raise AssertionError(js)

def choose(control, label):
    trigger = f"document.getElementById({control!r})"
    window.evaluate_js(f"{trigger}.click()")
    wait(f"{trigger}.getAttribute('aria-expanded') === 'true'")
    hit = window.evaluate_js(f'''(() => {{
        const trigger = {trigger};
        const list = document.getElementById(trigger.getAttribute("aria-controls"));
        const option = [...list.querySelectorAll("[role=option]")].find(
            element => element.querySelector(".choice-value").textContent.startsWith({label!r})
        );
        option.scrollIntoView({{block: "nearest"}});
        const rect = option.getBoundingClientRect();
        const target = document.elementFromPoint(rect.left + 10, rect.top + rect.height / 2);
        if (!option.contains(target)) return false;
        // A pointer can take focus off the trigger before the option click.
        trigger.blur();
        target.click();
        return true;
    }})()''')
    assert hit, label
    wait(f"{trigger}.querySelector('.choice-value').textContent.startsWith({label!r})")

def drive():
    try:
        wait("!!document.querySelector('#circuit-select:enabled')")
        choose("circuit-select", "GHZ (Aer noise)")
        window.evaluate_js("document.querySelector('.compare-circuits').click()")
        wait("!!document.querySelector('#compare-right')")
        choose("compare-right", "GHZ (ideal)")
        window.evaluate_js("document.querySelector('.compare-choices > button').click()")
        wait("document.querySelectorAll('.compare-side .comparison-outcomes .bar').length >= 2")
        result = window.evaluate_js('''({
            titles: [...document.querySelectorAll(".compare-side h3")].map(heading => heading.textContent),
            outcomes: [...document.querySelectorAll(".compare-side h4")].map(heading => heading.textContent),
            distance: document.querySelector(".compare .overlay-head .muted").textContent.trim(),
        })''')
        print(json.dumps(result), flush=True)
    finally:
        window.destroy()

webview.start(drive, private_mode=True)
"""


class Seen(BaseModel):
    """What the driver read off the page."""

    findings: list[str]
    finding_line: str | None
    finding_line_selection: bool
    shaded: list[str]
    source_header: str
    finding_location: str
    finding_jump: bool
    finding_severity: str
    next_step_weights: list[str]
    has_footer: bool
    circuit_names: list[str]
    circuit_menu_dismissed: bool
    source_markers: list[bool]
    gutter_aligned: bool
    finding_collapsed: bool
    shortcuts: str
    hovered_line: str | None
    gate_progress: str
    cursor_fills_rows: bool
    baseline_action: str
    resized: list[float]
    gates: int
    home: str
    initial_phase: str
    pictures: list[str]
    colors: list[str]
    scrolled: float
    down: list[str | None]
    right: str
    state: str
    has_outcome_selector: bool
    conditional_state: str
    measured_notice: str
    compare: str | None
    copied: list[str]
    selected: str
    selected_block: str
    painted_lines: list[int]
    selection_fills_rows: bool
    structure_rules: list[str]
    coverage_action: str
    kept_cursor: bool
    note: str
    checked: int
    images: list[int]


def _window_result(run: Path, driver: str) -> str:
    """Open the native window in a child process and return its last output line."""
    driven = subprocess.run(
        [sys.executable, "-c", driver, str(run)],
        env={**os.environ, "MPLBACKEND": "Agg"},
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )
    assert driven.returncode == 0, driven.stderr
    assert driven.stdout.strip(), driven.stderr
    return driven.stdout.strip().splitlines()[-1]


def _check_circuit_names(run: Path, names: list[str]) -> None:
    programs = [program for program in Bridge(run).overview()["programs"] if program["ops"] > 0]
    assert len(set(names)) == len(programs) == len(names)
    for name, program in zip(names, programs):
        sdk_name = program["name"] or program["id"]
        assert name in {sdk_name, f"{sdk_name} ({program['id']})"}


@pytest.mark.parametrize("analysed", [True, False], ids=["analysed", "unanalysed"])
def test_window_renders_and_steps(tmp_path: Path, analysed: bool) -> None:
    """The p01 run opens on its S1 finding (after analysing it if needed); keys step; Compare."""
    runs = tmp_path / ".qisdebug" / "runs"
    buggy = record_script("buggy.py", CORPUS / "p01_compose_not_inplace", runs)
    record_script("fixed.py", CORPUS / "p01_compose_not_inplace", runs)
    if not analysed:
        buggy = unanalysed_copy(buggy, buggy.with_name("2000-01-01T00-00-00-000-buggy.qdrun"))
    seen = Seen.model_validate_json(_window_result(buggy, DRIVER))
    assert seen.findings == ["S1"]
    assert seen.finding_line == "16"
    assert seen.finding_line_selection
    assert seen.shaded == ["16"]
    assert seen.source_header == "Source"
    assert seen.finding_location == "Go to line 16" and seen.finding_jump
    assert seen.finding_severity == "Problem"
    assert seen.finding_collapsed and not seen.has_footer and seen.circuit_menu_dismissed
    assert "Keyboard shortcuts" in seen.shortcuts and "Step through instructions" in seen.shortcuts
    _check_circuit_names(buggy, seen.circuit_names)
    assert seen.next_step_weights == ["400", "400"]
    assert all(seen.source_markers)
    assert seen.gutter_aligned and seen.cursor_fills_rows
    assert seen.hovered_line == "17"
    assert seen.gate_progress.startswith("After 1 instruction")
    before, dragged, reset = seen.resized
    assert abs(dragged - before - 120) < 3 and abs(reset - before) < 3
    assert seen.gates == 2
    assert seen.home.startswith("After 0 instructions")
    assert seen.initial_phase == "0"
    bloch, drawing, bloch_again, light, dark = seen.pictures
    assert bloch and drawing and bloch != drawing and bloch_again == bloch
    assert seen.colors[:2] == ["light", "dark"] and seen.colors[2] in {"light", "dark"}
    assert light and dark and light != dark
    assert (runs.parent / "color-mode").read_text(encoding="utf-8").strip() == "system"
    assert seen.down == ["10", "11", "16", "17"]
    assert seen.right.startswith("After 1 instruction")
    assert seen.scrolled > 0
    assert (
        "Expected outcomes" in seen.state and "100.00%" in seen.state and "|0⟩" in seen.state
        and "Remaining qubits" in seen.state and not seen.has_outcome_selector
        and "Expected outcomes" in seen.conditional_state
        and "Ideal simulation" in seen.conditional_state
        and "|0⟩" in seen.conditional_state and "Recorded outcomes" in seen.measured_notice
        and "All qubits have been measured" in seen.measured_notice
    )
    assert "Finding gone S1" in (seen.compare or "") and "line 16" in (seen.compare or "").lower()
    assert seen.baseline_action == "Use as baseline"
    # Each copy is its own bridge call on its own thread, so they finish in
    # any order; each pane's text must be there.
    assert seen.selected in seen.copied and seen.kept_cursor
    assert seen.selected_block in seen.copied and "\n\n\n" in seen.selected_block
    assert seen.painted_lines == [12, 13, 14, 15]
    assert seen.selection_fills_rows
    assert seen.structure_rules.index("S1") < seen.structure_rules.index("S2")
    assert seen.structure_rules.index("S2") < seen.structure_rules.index("S10")
    assert seen.coverage_action == "Go to line 16"
    assert len(seen.images) == 1 and seen.images[0] > 1000
    assert any(text.startswith("Expected outcomes (ideal simulation)") for text in seen.copied)
    assert any(text.startswith("PROBLEM S1 buggy.py:16") for text in seen.copied)
    assert seen.note.startswith("Copied")
    assert seen.checked >= 1


def test_window_arrows_move_between_visible_circuit_items(tmp_path: Path) -> None:
    """The window cursor visits a folded group in one step and follows its visible box."""
    run = record_script("buggy.py", CORPUS / "p21_ancilla_not_uncomputed", tmp_path / "runs")
    assert json.loads(_window_result(run, FOLD_DRIVER)) == {"stepped": True}


def test_window_probability_bar_colors(tmp_path: Path) -> None:
    """Current, measured and remaining distributions use different fills in both themes."""
    runs = tmp_path / ".qisdebug" / "runs"
    run = record_script("buggy.py", CORPUS / "p01_compose_not_inplace", runs)
    palettes = json.loads(_window_result(run, PROBABILITY_DRIVER))
    assert len(palettes) == 2
    for current, measured, remaining, marginal in palettes:
        assert len({current, measured, remaining}) == 3 and marginal == remaining


def test_window_selects_circuits_and_compares_their_recorded_outcomes(tmp_path: Path) -> None:
    """The menu accepts a pointer click and Compare shows the requested measured circuits."""
    (tmp_path / "two.py").write_text(
        "from qiskit import QuantumCircuit\n"
        "from qiskit.providers.basic_provider import BasicSimulator\n"
        "ideal = QuantumCircuit(1, 1, name='GHZ (ideal)')\n"
        "sampled = QuantumCircuit(1, 1, name='GHZ (Aer noise)')\n"
        "sampled.x(0)\n"
        "for circuit in (ideal, sampled):\n"
        "    circuit.measure(0, 0)\n"
        "    BasicSimulator().run(circuit, shots=8).result()\n",
        encoding="utf-8",
    )
    run = record_script("two.py", tmp_path, tmp_path / ".qisdebug" / "runs")
    result = json.loads(_window_result(run, CIRCUIT_COMPARE_DRIVER))
    assert result["titles"] == ["GHZ (Aer noise)", "GHZ (ideal)"]
    assert result["outcomes"].count("Recorded outcomes") == 2
    assert result["distance"] == "Outcome distance 100.0%"


def test_window_file_tabs_scroll_and_follow_the_source(multi_file_run: Path) -> None:
    """The source pane opens the selected file and brings its tab into view."""
    assert _window_result(multi_file_run, SOURCE_TABS_DRIVER) == "source tabs verified"


def test_window_uses_local_register_indices(tmp_path: Path) -> None:
    """Named wires use local indices and measurements land on the right classical bus."""
    script = tmp_path / "registers.py"
    script.write_text(
        "from qiskit import ClassicalRegister, QuantumCircuit, QuantumRegister\n"
        "search = QuantumRegister(2, 'search')\n"
        "flag = QuantumRegister(1, 'flag')\n"
        "result = ClassicalRegister(3, 'result')\n"
        "other = ClassicalRegister(2, 'other')\n"
        "qc = QuantumCircuit(search, flag, result, other)\n"
        "qc.h(search[0])\n"
        "qc.measure(search[0], result[2])\n"
        "qc.measure(search[1], result[0])\n"
        "qc.measure(flag[0], other[1])\n",
        encoding="utf-8",
    )
    run = record_script(script.name, tmp_path, tmp_path / ".qisdebug" / "runs")
    seen = json.loads(_window_result(run, REGISTER_DRIVER))
    assert seen["labels"] == [["search_0", "0"], ["search_1", "1"], ["flag_0", "0"]]
    assert seen["buses"] == [2, 2]
    assert seen["destinations"] == [
        ["2", "measure on search_0 into result_2"],
        ["0", "measure on search_1 into result_0"],
        ["1", "measure on flag_0 into other_1"],
    ]
    assert seen["square_gates"]
    order = ["Qubit flag_0", "Qubit search_1", "Qubit search_0"]
    assert seen["basis"] == seen["amplitude_order"] == order
    assert seen["marginals"] == [
        "P(search_0 = 1) = 0.0000",
        "P(search_1 = 1) = 0.0000",
        "P(flag_0 = 1) = 0.0000",
    ]
