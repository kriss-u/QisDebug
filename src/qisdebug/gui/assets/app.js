// The qisdebug window. One cursor (a circuit and how many of its
// instructions have been applied) drives all three panes: the findings, the
// source line that added the cursor's instruction, and the circuit with the
// state after it. Every piece of data comes from the bridge, which only calls
// core.query; this file holds view state and nothing else.
import { h, render } from "preact";
import { useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import htm from "htm";
import { Circuit } from "./circuit.js";
import { CompareView } from "./compare.js";
import { CopyButton } from "./copy.js";
import { StatePane } from "./state.js";

const html = htm.bind(h);
const WATCH_MS = 3000;
const systemDark = window.matchMedia("(prefers-color-scheme: dark)");
document.documentElement.dataset.color = systemDark.matches ? "dark" : "light";

function whenReady() {
  return new Promise((resolve) => {
    if (typeof window.pywebview?.api?.color_mode === "function") resolve(window.pywebview.api);
    else window.addEventListener("pywebviewready", () => resolve(window.pywebview.api), { once: true });
  });
}

const loc = (at) => (at ? `${at.file}:${at.line}` : "-");

// Text from qisdebug marks code with backticks (`compose()`); draw those
// parts as inline code and the rest as plain text.
function withCode(text) {
  if (!text) return text;
  return text.split(/(`[^`]+`)/).map((part) => (part.length > 2 && part.startsWith("`") && part.endsWith("`")
    ? html`<code class="inline">${part.slice(1, -1)}</code>`
    : part));
}
const short = (value) => {
  const text = typeof value === "string" ? value : JSON.stringify(value);
  return text.length > 160 ? text.slice(0, 157) + "…" : text;
};

// Every finding's line in ``file``, with the worst severity on it, so the
// source pane can shade them all, as the terminal view does.
function severities(findings, file) {
  const lines = {};
  for (const f of findings) {
    if (f.at && f.at.file === file && lines[f.at.line] !== "problem") lines[f.at.line] = f.severity;
  }
  return lines;
}

const clamp = (value, low, high) => Math.max(low, Math.min(value, high));

// A bar between two panes. Dragging it reports the pointer's position until
// the button is released; double-clicking puts the panes back.
function Splitter({ rows, onDrag, onReset }) {
  const start = (event) => {
    event.preventDefault();
    const bar = event.currentTarget;
    try {
      bar.setPointerCapture(event.pointerId);
    } catch (error) {
      // The pointer can be gone before the handler runs (released already,
      // or a synthetic event); dragging still works while it stays on the bar.
    }
    const move = (e) => onDrag(e.clientX, e.clientY);
    // The resize cursor stays on the whole page while dragging, even where
    // the pointer runs ahead of the bar.
    const dragging = rows ? "resizing-rows" : "resizing-cols";
    document.body.classList.add(dragging);
    const stop = () => {
      document.body.classList.remove(dragging);
      bar.removeEventListener("pointermove", move);
      bar.removeEventListener("pointerup", stop);
      bar.removeEventListener("pointercancel", stop);
    };
    bar.addEventListener("pointermove", move);
    bar.addEventListener("pointerup", stop);
    bar.addEventListener("pointercancel", stop);
  };
  return html`<div class=${`splitter ${rows ? "rows" : "cols"}`} onPointerDown=${start} onDblClick=${onReset}
                   title="Drag to resize; double-click to reset" />`;
}

const lineNumber = (at) => (at ? Number(at.slice(at.lastIndexOf(":") + 1)) || 0 : 0);

function stepFunction(groups, upto, direction) {
  const i = upto - 1;
  const g = groups.findIndex((group) => i >= group.op_start && i <= group.op_end);
  if (direction > 0) {
    const next = g < 0 ? groups[0] : groups[g + 1];
    return next ? next.op_end + 1 : upto;
  }
  if (g <= 0) return 0;
  return groups[g - 1].op_end + 1;
}

// The run's script and when it started on the left; its verdict and Rerun on
// the right. The window's title bar carries the name QisDebug.
function Header({ ov, busy, onRerun, colorMode, onColorMode }) {
  const analysing = ov.analysis.state === "pending" || ov.analysis.state === "running";
  return html`
    <header>
      <span class="run-title" title=${`${ov.run_id}\n${ov.path}`}>
        <span class="run-script">${ov.script || "(no script)"}</span>
        <span class="run-when">${whenText(ov.started)}</span>
      </span>
      <span class="spacer" />
      ${analysing
        ? html`<span class="pill">Analysing…</span>`
        : html`<span class="run-verdict"><${Verdict} analysis=${ov.analysis.state} problems=${ov.problems} warnings=${ov.warnings} ignored=${ov.ignored} /></span>`}
      <button disabled=${busy || !ov.can_rerun} title=${ov.rerun_refused || "run the script again with qisdebug run"}
              onClick=${onRerun}>${busy ? "Running…" : "Rerun"}</button>
      <label class="color-mode">Color mode
        <select value=${colorMode} onChange=${(event) => onColorMode(event.currentTarget.value)}>
          <option value="system">System</option>
          <option value="light">Light</option>
          <option value="dark">Dark</option>
        </select>
      </label>
    </header>`;
}

function FindingCard({ finding, selected, detail, onSelect, onSource, onCompare, onCopy }) {
  const evidence = Object.entries(finding.evidence)
    .filter(([, v]) => v !== null && !(Array.isArray(v) && v.length === 0));
  return html`
    <li class=${`finding ${finding.severity} ${selected ? "selected" : ""}`} onClick=${() => onSelect(finding)}>
      <div class="finding-head">
        <span class=${`badge ${finding.severity}`}>${finding.severity}</span>
        <span class="rule">${finding.rule}</span>
        <span class="check-title">${withCode(finding.title)}</span>
        <span class="where">${loc(finding.at)}</span>
        <${CopyButton} title="Copy the finding as text" onCopy=${() => onCopy(finding.id)} />
      </div>
      <p>${withCode(finding.message)}</p>
      ${selected && detail && html`
        <div class="finding-detail" onClick=${(e) => e.stopPropagation()}>
          ${evidence.length > 0 && html`
            <dl>${evidence.map(([k, v]) => html`<dt>${k}</dt><dd>${short(v)}</dd>`)}</dl>`}
          ${finding.next_step && html`<p class="next-step">${withCode(finding.next_step)}</p>`}
          ${finding.target && finding.target.compared_with && html`
            <button class="small" onClick=${() => onCompare(finding.id)}>
              Compare with ${finding.target.compared_with.label} side by side</button>`}
          ${finding.related.length > 0 && html`
            <p class="related">Related:
              ${finding.related.map((r) => html` <a onClick=${() => onSource(r.file, r.line)}>${loc(r)}</a>`)}
            </p>`}
        </div>`}
    </li>`;
}

// What a coverage status means, by its first word, so "ok" or "n/a" is never
// read as more (or less) than it is.
const STATUS_MEANINGS = {
  "ok": "It examined everything of its kind in the run and none had the problem.",
  "problem": "It found a problem; the finding is listed under Findings.",
  "warning": "It found something that is probably a mistake; see Findings.",
  "n/a": "The run had nothing of this kind, so there was nothing to check. That is not a pass.",
  "skipped": "The run had something of this kind, but it could not be checked (the reason is given). That is not a pass.",
};
const statusKind = (status) => status.split(":")[0].split(" ")[0];
const statusDetail = (status) => (status.includes(":") ? status.slice(status.indexOf(":") + 1).trim() : "");

function Coverage({ coverage, groups, onGo }) {
  const [opened, setOpened] = useState(new Set());
  const toggle = (rule) => setOpened((all) => {
    const next = new Set(all);
    if (next.has(rule)) next.delete(rule); else next.add(rule);
    return next;
  });
  const gaps = Object.entries(coverage.hooks).filter(([, attached]) => !attached);
  return html`
    <div class="coverage">
      <p class="muted coverage-hint">Every check, by group. Open one to see what it looks for and the lines it examined.</p>
      ${groups.map((group) => html`
        <h4 class="group-heading">${group.title}</h4>
        <ul class="checks">
          ${group.checks.map((row) => html`
            <li class=${`check ${statusKind(row.status)} ${opened.has(row.rule) ? "open" : ""}`}>
              <div class="check-head" onClick=${() => toggle(row.rule)}>
                <span class="chevron">${opened.has(row.rule) ? "▾" : "▸"}</span>
                <span class="rule">${row.rule}</span>
                <span class="check-name">
                  <span class="check-title">${withCode(row.title)}</span>
                  ${statusDetail(row.status) && html`<span class="status-detail">${withCode(statusDetail(row.status))}</span>`}
                </span>
                <span class="status">${statusKind(row.status)}</span>
              </div>
              ${opened.has(row.rule) && html`
                <div class="check-body">
                  <p>${withCode(row.summary)}</p>
                  <p class="muted">${STATUS_MEANINGS[statusKind(row.status)] || ""}</p>
                  ${row.places.length > 0
                    ? html`<div class="places">${row.places.map((at) => html`
                        <a class="place" onClick=${() => onGo(at)}>${at}</a>`)}</div>`
                    : html`<p class="muted">No lines to show.</p>`}
                </div>`}
            </li>`)}
        </ul>`)}
      ${gaps.length > 0 && html`<p class="warn">Hook layers not attached: ${gaps.map(([n]) => n).join(", ")}</p>`}
      ${coverage.hook_errors.length > 0 && html`
        <h4>Recording errors</h4>
        <ul>${coverage.hook_errors.map((e) => html`<li><code>${e.hook}</code> ${e.message}</li>`)}</ul>`}
    </div>`;
}

// Times in words: "Today 1:10:13 PM", "Yesterday 9:42 AM", "Nov 27, 2:05 PM",
// and how long ago, so two runs are easy to tell apart.
const pad = (n) => String(n).padStart(2, "0");
function whenText(seconds) {
  if (!seconds) return "";
  const date = new Date(seconds * 1000);
  const now = new Date();
  const meridiem = date.getHours() < 12 ? "AM" : "PM";
  const hour = date.getHours() % 12 || 12;
  const clock = `${hour}:${pad(date.getMinutes())}`;
  const day = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const then = new Date(date.getFullYear(), date.getMonth(), date.getDate());
  const days = Math.round((day - then) / 86400000);
  if (days === 0) return `Today ${clock}:${pad(date.getSeconds())} ${meridiem}`;
  if (days === 1) return `Yesterday ${clock} ${meridiem}`;
  const month = date.toLocaleString(undefined, { month: "short" });
  const year = date.getFullYear() === now.getFullYear() ? "" : ` ${date.getFullYear()}`;
  return `${month} ${date.getDate()}${year}, ${clock} ${meridiem}`;
}
function agoText(seconds) {
  const gone = Math.max(0, Date.now() / 1000 - seconds);
  if (gone < 45) return "just now";
  if (gone < 3600) return `${Math.round(gone / 60)} min ago`;
  if (gone < 86400) return `${Math.round(gone / 3600)} h ago`;
  return `${Math.round(gone / 86400)} days ago`;
}
const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

function Verdict({ analysis, problems, warnings, ignored = 0 }) {
  if (analysis !== "done") return html`<span class="pill">${analysis}</span>`;
  const quiet = ignored > 0 &&
    html`<span class="pill" title="silenced by # qisdebug: ignore comments; listed under Coverage">${ignored} ignored</span>`;
  if (!problems && !warnings) return html`<span class="pill good">No findings</span>${quiet}`;
  return html`
    ${problems > 0 && html`<span class="pill problem">${plural(problems, "problem")}</span>`}
    ${warnings > 0 && html`<span class="pill warning">${plural(warnings, "warning")}</span>`}
    ${quiet}`;
}

function Runs({ api, ov, onOpen, onCompared, onBaseline }) {
  const [list, setList] = useState(null);
  // Listed again when the open run is analysed anew (a new baseline), not only when it changes.
  useEffect(() => { api.runs().then(setList); }, [ov.path, ov.baseline, ov.problems, ov.warnings]);
  if (list === null) return html`<p class="muted">Listing runs…</p>`;
  if (list.error) return html`<p class="muted">${list.error}</p>`;
  return html`
    <p class="muted runs-note">${ov.baseline
      ? html`Findings compare with the baseline <code class="inline">${ov.baseline.split(/[\\/]/).pop()}</code> (E2).`
      : "No baseline: pick a run below to compare every circuit's outcomes with it (E2)."}</p>
    <ul class="runs">
      ${list.runs.map((r) => {
        const current = r.path === list.current;
        // By file name: the two paths may be spelled differently (relative, resolved).
        const isBaseline = Boolean(ov.baseline) && ov.baseline === r.path;
        return html`
          <li class=${`run ${current ? "current" : ""}`} title=${r.id}>
            <div class="run-top">
              <span class="run-script">${r.script || "(no script)"}</span>
              ${current && html`<span class="pill accent">Open</span>`}
              ${isBaseline && html`<span class="pill">Baseline</span>`}
              <span class="run-ago">${agoText(r.started)}</span>
            </div>
            <div class="run-when">${whenText(r.started)}</div>
            <div class="run-verdict"><${Verdict} ...${r} /></div>
            ${!current && html`
              <div class="actions">
                <button onClick=${() => onOpen(r.id)}>Open</button>
                <button onClick=${() => api.compare(r.id).then((d) => onCompared({ ...d, other: r }))}>Compare with this run</button>
                ${!isBaseline && html`<button title="Analyse the open run again, comparing each circuit's outcomes with this run (E2)" onClick=${() => onBaseline(r.id)}>Use as baseline</button>`}
              </div>`}
          </li>`;
      })}
    </ul>`;
}

function Comparison({ diff, ov, onJump, onClose }) {
  if (diff.error) return html`<div class="comparison"><p class="muted">${diff.error}</p></div>`;
  const other = diff.other || {};
  const change = (n) => `${n >= 0 ? "+" : ""}${n}`;
  return html`
    <div class="comparison">
      <div class="comparison-head">
        <div class="comparison-runs">
          <span class="muted">Comparing</span>
          <span><strong>this run</strong> <span class="muted">${whenText(ov.started)}</span></span>
          <span class="arrow">→</span>
          <span><strong>${other.script || "other run"}</strong> <span class="muted">${whenText(other.started)}</span></span>
        </div>
        <button class="small" onClick=${onClose}>Close</button>
      </div>
      ${(diff.findings_only_in_a.length > 0 || diff.findings_only_in_b.length > 0) && html`
        <div class="comparison-findings">
          ${diff.findings_only_in_a.map((k) => html`<span class="pill good">Finding gone: ${k}</span>`)}
          ${diff.findings_only_in_b.map((k) => html`<span class="pill problem">New finding: ${k}</span>`)}
        </div>`}
      ${diff.programs.length === 0 && html`<p class="muted">No differences in the circuits that ran.</p>`}
      ${diff.programs.map((p) => html`
        <div class="diff-entry">
          <div class="diff-name">
            <strong>${p.name || p.program_a}</strong>
            <span class="chip">size ${change(p.size_delta)}</span>
            <span class="chip">depth ${change(p.depth_delta)}</span>
          </div>
          ${p.first_divergent_op !== null && html`
            <div class="diff-first">First different instruction (#${p.first_divergent_op}):
              <a onClick=${() => onJump(p.program_a, p.first_divergent_op + 1)}>${p.op_a ? `${p.op_a.name} at ${p.at_a}` : "(nothing)"}</a>
              <span class="arrow">→</span> ${p.op_b ? `${p.op_b.name} at ${p.at_b}` : "(nothing)"}</div>`}
          ${p.counts_total_variation !== null && html`<div class="muted">Counts differ by ${(p.counts_total_variation * 100).toFixed(1)}% (total variation)</div>`}
        </div>`)}
    </div>`;
}

function Source({ api, file, focus, findingLine, findingLines, cursorLine, shownLine, onLine, onHover, onMarked }) {
  const [text, setText] = useState(null);
  const body = useRef(null);
  useEffect(() => {
    if (!file) return;
    setText(null);
    api.source(file).then((reply) => {
      setText(reply);
      onMarked(reply.error ? [] : reply.lines.filter((l) => l.marked).map((l) => l.number));
    });
  }, [file]);
  useEffect(() => {
    const row = body.current && body.current.querySelector(`[data-line="${focus}"]`);
    if (row) row.scrollIntoView({ block: "center" });
  }, [text, focus]);
  if (!file) return html`<section class="source"><p class="muted">No source recorded.</p></section>`;
  if (text === null) return html`<section class="source"><p class="muted">Reading ${file}…</p></section>`;
  if (text.error) return html`<section class="source"><p class="muted">${text.error}</p></section>`;
  return html`
    <section class="source">
      <div class="source-head"><code>${file}</code>
        <span class="legend">
          <span class="dot">●</span> added gates
          <span class="swatch problem" /> problem
          <span class="swatch warning" /> warning
          <span class="swatch cursor" /> cursor
        </span>
        ${text.changed_since_run && html`<span class="warn">changed since the run was recorded</span>`}
        ${text.missing && html`<span class="warn">not readable now</span>`}
      </div>
      <div class="code" ref=${body}>
        ${text.lines.map((line, i) => html`
          <div data-line=${line.number}
               class=${["line", line.marked ? "active" : "", line.number === cursorLine ? "cursor" : "",
                        findingLines[line.number] ? `finding-${findingLines[line.number]}` : "",
                        line.number === findingLine ? "finding-line" : "",
                        line.number === shownLine ? "shown-line" : ""].join(" ")}
               onClick=${line.marked || findingLines[line.number] ? () => onLine(line.number) : undefined}
               onMouseEnter=${line.marked ? () => onHover(`${file}:${line.number}`) : undefined}
               onMouseLeave=${line.marked ? () => onHover(null) : undefined}>
            <span class="gutter">${line.marked ? "●" : ""}</span>
            <span class="number">${line.number}</span>
            <span class="text" dangerouslySetInnerHTML=${{ __html: text.html[i] || "" }} />
          </div>`)}
      </div>
    </section>`;
}

function App({ api, preference }) {
  const [colorMode, setColorMode] = useState(preference.mode);
  const [prefersDark, setPrefersDark] = useState(systemDark.matches);
  const dark = colorMode === "dark" || (colorMode === "system" && prefersDark);
  const colorRevision = useRef(preference.revision);
  const [ov, setOv] = useState(null);
  const [cursor, setCursor] = useState(null);
  const [views, setViews] = useState({});
  const [state, setState] = useState(null);
  const [selected, setSelected] = useState(null);
  const [detail, setDetail] = useState(null);
  const [tab, setTab] = useState("findings");
  const [file, setFile] = useState(null);
  const [focus, setFocus] = useState(null);
  const [hoverLine, setHoverLine] = useState(null);
  // A line shown from the Coverage tab that the cursor cannot stand on (it
  // added no gates and has no finding): scrolled to and shaded until the
  // cursor moves.
  const [shown, setShown] = useState(null);
  // The circuit drawn over the whole window, still interactive; Esc closes it.
  const [full, setFull] = useState(false);
  const [collapsed, setCollapsed] = useState({});
  // A short note that text was copied, cleared after a moment.
  const [note, setNote] = useState(null);
  const noteTimer = useRef(null);
  const [diff, setDiff] = useState(null);
  // The finding whose two circuits are shown side by side (E2, P5), if any.
  const [comparing, setComparing] = useState(null);
  const [newer, setNewer] = useState([]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState(null);
  useLayoutEffect(() => {
    document.documentElement.dataset.color = dark ? "dark" : "light";
  }, [dark]);

  useEffect(() => {
    const match = () => setPrefersDark(systemDark.matches);
    systemDark.addEventListener("change", match);
    match();
    return () => systemDark.removeEventListener("change", match);
  }, []);

  const changeColorMode = (mode) => {
    setColorMode(mode);
    const revision = ++colorRevision.current;
    api.color_mode(mode, revision).then((reply) => {
      if (reply.error && revision === colorRevision.current) setMessage(reply.error);
    }).catch(() => {
      if (revision === colorRevision.current) setMessage("Could not save the color mode.");
    });
  };
  const loaded = useRef(new Map());
  // Bumped by every start(); a cursor move whose circuit arrives after a
  // newer start (the analysis finishing, a rerun) is dropped, not applied.
  const generation = useRef(0);
  const mainRef = useRef(null);
  const [sizes, setSizes] = useState({});
  // Lines in the open file that added instructions (the dotted ones), and
  // the line ↑ ↓ last went to while its cursor move is still on its way.
  const [marked, setMarked] = useState([]);
  const pending = useRef(null);
  useEffect(() => { pending.current = null; setShown(null); }, [cursor]);

  const view = cursor && views[cursor.program];
  const ops = view && !view.error ? view.ops : [];
  const currentOp = cursor && cursor.upto > 0 ? ops[cursor.upto - 1] : null;

  const start = (overview) => {
    if (overview.error) { setMessage(overview.error); return; }
    setOv(overview);
    generation.current += 1;
    if (overview.analysis.state === "pending" || overview.analysis.state === "running") {
      api.analyse().then((done) => (done.error ? setMessage(done.error) : start(done)));
    }
    loaded.current = new Map();
    setViews({});
    setSelected(null);
    setDetail(null);
    setDiff(null);
    setNewer([]);
    setCollapsed({});
    const first = overview.findings.find((f) => f.target) || null;
    const program = first ? first.target.program : (overview.programs.find((p) => p.ops > 0) || {}).id;
    if (first) selectFinding(first);
    else if (program) moveTo(program, overview.programs.find((p) => p.id === program).ops);
    else setFile(overview.files[0] || null);
  };

  useEffect(() => { api.overview().then(start); }, []);

  // The bridge puts the text on the system clipboard; where it has no tool
  // for it (Linux without wl-copy or xclip), the page tries its own.
  const copied = (reply) => reply.then((r) => {
    if (r.error) { setMessage(r.error); return; }
    if (r.image) {
      if (!r.copied && navigator.clipboard && window.ClipboardItem) {
        fetch(`data:image/png;base64,${r.image}`).then((b) => b.blob())
          .then((blob) => navigator.clipboard.write([new ClipboardItem({ "image/png": blob })])).catch(() => {});
      }
      setNote(r.first_op > 0 ? `Copied the circuit as an image (from instruction ${r.first_op + 1})` : "Copied the circuit as an image");
    } else {
      if (!r.copied && navigator.clipboard) navigator.clipboard.writeText(r.text).catch(() => {});
      const lines = r.text.split("\n").length;
      setNote(r.as_text ? `Copied the circuit as text (${r.as_text})` : `Copied ${lines} line${lines === 1 ? "" : "s"}`);
    }
    clearTimeout(noteTimer.current);
    noteTimer.current = setTimeout(() => setNote(null), 1800);
  });

  // Selecting text copies it, as in a terminal. A drag that selects is not a
  // click, so it never moves the cursor or picks a finding.
  useEffect(() => {
    let down = null;
    let swallow = false;
    const onDown = (event) => { down = [event.clientX, event.clientY]; swallow = false; };
    const onUp = (event) => {
      const dragged = down && Math.hypot(event.clientX - down[0], event.clientY - down[1]) > 3;
      down = null;
      const text = dragged ? window.getSelection().toString() : "";
      if (!text.trim()) return;
      swallow = true;
      copied(api.copy("selection", text));
    };
    const onClick = (event) => {
      if (!swallow) return;
      swallow = false;
      event.stopPropagation();
      event.preventDefault();
    };
    window.addEventListener("mousedown", onDown, true);
    window.addEventListener("mouseup", onUp, true);
    window.addEventListener("click", onClick, true);
    return () => {
      window.removeEventListener("mousedown", onDown, true);
      window.removeEventListener("mouseup", onUp, true);
      window.removeEventListener("click", onClick, true);
    };
  }, []);

  useEffect(() => {
    if (!ov) return undefined;
    const timer = setInterval(() => api.watch_runs().then((r) => setNewer(r.newer || [])), WATCH_MS);
    return () => clearInterval(timer);
  }, [ov && ov.path]);

  const ensureView = (program) => {
    const cache = loaded.current;
    if (!cache.has(program)) {
      cache.set(program, api.program(program).then((v) => {
        setViews((all) => ({ ...all, [program]: v }));
        return v;
      }));
    }
    return cache.get(program);
  };

  // ``line`` puts the cursor on a finding's line at that point, rather
  // than on the line of the last instruction applied.
  const moveTo = (program, upto, line = null) => {
    const asked = generation.current;
    ensureView(program).then((v) => {
      if (asked !== generation.current) return;
      if (v.error) { setMessage(v.error); return; }
      const bounded = Math.max(0, Math.min(upto, v.ops.length));
      setCursor({ program, upto: bounded, line });
      const op = bounded > 0 ? v.ops[bounded - 1] : v.ops[0];
      const at = line || (op && op.at);
      if (at) {
        setFile(at.slice(0, at.lastIndexOf(":")));
        setFocus(lineNumber(at));
      }
    });
  };

  useEffect(() => {
    if (!cursor) return;
    setState(null);
    let live = true;
    api.state(cursor.program, cursor.upto, 16).then((s) => live && setState(s));
    return () => { live = false; };
  }, [cursor && cursor.program, cursor && cursor.upto]);

  const selectFinding = (finding) => {
    setSelected(finding.id);
    setDetail(null);
    api.finding(finding.id).then(setDetail);
    if (finding.target) {
      ensureView(finding.target.program).then((v) => {
        const stop = !v.error && v.stops.find((s) => s.finding === finding.id);
        if (stop) moveTo(v.program.id, stop.upto, stop.at);
      });
    }
    if (finding.at) { setFile(finding.at.file); setFocus(finding.at.line); }
  };

  // Go to a line a check examined: as a click in the source when the cursor
  // can stand there (a finding, or a line that built gates), else show it.
  const goTo = (at) => {
    const path = at.slice(0, at.lastIndexOf(":"));
    const line = lineNumber(at);
    setFile(path);
    setFocus(line);
    const here = ov.findings.find((f) => f.at && f.at.file === path && f.at.line === line);
    if (here) { selectFinding(here); return; }
    api.ops_at(at).then((reply) => {
      if (reply.chosen) moveTo(reply.chosen.program, reply.chosen.op_end + 1);
      else setShown({ file: path, line });
    });
  };

  const onLine = (line) => {
    const here = ov.findings.find((f) => f.at && f.at.file === file && f.at.line === line);
    if (here) { selectFinding(here); return; }
    api.ops_at(`${file}:${line}`).then((reply) => {
      if (reply.error) { setMessage(reply.error); return; }
      if (reply.chosen) moveTo(reply.chosen.program, reply.chosen.op_end + 1);
    });
  };

  const rerun = () => {
    setBusy(true);
    setMessage(null);
    api.rerun().then((reply) => { setBusy(false); start(reply); });
  };

  const openRun = (ref) => api.open_run(ref).then(start);

  useEffect(() => {
    const onKey = (event) => {
      if (comparing || !cursor || !view || view.error || ["INPUT", "SELECT", "TEXTAREA"].includes(event.target.tagName)) return;
      if (event.key === "Escape" && full) { setFull(false); return; }
      const n = ops.length;
      const code = document.querySelector(".source .code");
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        // ↑ ↓ go to the next clickable line in the file (dotted, or with a
        // finding), as a click would, whichever circuit it built; with none
        // left that way, the source scrolls so the rest stays in reach.
        event.preventDefault();
        const down = event.key === "ArrowDown";
        const findingLines = Object.keys(severities(ov.findings, file)).map(Number);
        const lines = [...new Set([...marked, ...findingLines])].sort((a, b) => a - b);
        const at = cursor.line || (cursor.upto > 0 ? ops[cursor.upto - 1].at : null);
        const here = pending.current ?? (at && at.startsWith(file + ":") ? lineNumber(at) : -1);
        const target = down ? lines.find((l) => l > here) : lines.filter((l) => l < here).pop();
        if (target === undefined) {
          if (code) code.scrollBy({ top: down ? 19 : -19 });
          return;
        }
        pending.current = target;
        onLine(target);
        return;
      }
      const moves = {
        ArrowRight: () => ({ upto: cursor.upto + 1 }),
        ArrowLeft: () => ({ upto: cursor.upto - 1 }),
        "]": () => ({ upto: stepFunction(view.groups, cursor.upto, 1) }),
        "[": () => ({ upto: stepFunction(view.groups, cursor.upto, -1) }),
        Home: () => ({ upto: 0 }),
        End: () => ({ upto: n }),
      };
      if ((event.key === "PageDown" || event.key === "PageUp") && code) {
        event.preventDefault();
        code.scrollBy({ top: (event.key === "PageDown" ? 1 : -1) * (code.clientHeight - 40) });
        return;
      }
      const move = moves[event.key];
      if (!move) return;
      event.preventDefault();
      moveTo(cursor.program, move().upto);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [cursor, view, file, marked, ov, full, comparing]);

  const widthOf = (selector) => mainRef.current.querySelector(selector).getBoundingClientRect().width;
  // A side pane may grow until the middle and the other side pane are at
  // their minimum widths; the other side pane gives up room as it does.
  const MIDDLE = 260;
  const SIDE = 240;
  const resize = (side, width) => {
    const box = mainRef.current.getBoundingClientRect();
    const other = side === "left" ? "right" : "left";
    const mine = clamp(width, SIDE, box.width - MIDDLE - SIDE - 12);
    const theirs = sizes[other] || widthOf(other === "left" ? "aside.left" : "section.right");
    setSizes({ ...sizes, [side]: mine, [other]: clamp(theirs, SIDE, box.width - MIDDLE - mine - 12) });
  };
  const dragLeft = (x) => resize("left", x - mainRef.current.getBoundingClientRect().left);
  const dragRight = (x) => resize("right", mainRef.current.getBoundingClientRect().right - x);
  const dragCircuit = (y) => {
    const top = mainRef.current.querySelector(".circuit-box").getBoundingClientRect().top;
    const column = mainRef.current.querySelector("section.right").getBoundingClientRect();
    setSizes({ ...sizes, circuit: clamp(y - top, 60, column.bottom - top - 120) });
  };
  const columns = [
    sizes.left ? `${sizes.left}px` : "minmax(280px, 26%)",
    "6px",
    "minmax(260px, 1fr)",
    "6px",
    sizes.right ? `${sizes.right}px` : "minmax(380px, 1.2fr)",
  ].join(" ");

  if (message && !ov) return html`<p class="loading">${message}</p>`;
  if (!ov) return html`<p class="loading">Loading the run…</p>`;

  const finding = ov.findings.find((f) => f.id === selected);
  const target = finding && finding.target && cursor && finding.target.program === cursor.program
    && finding.target.op_start !== null ? { start: finding.target.op_start, end: finding.target.op_end } : null;
  const programs = ov.programs.filter((p) => p.ops > 0);
  const toggles = cursor ? (collapsed[cursor.program] || new Set()) : new Set();
  const cursorAt = (cursor && cursor.line) || (currentOp && currentOp.at);
  const cursorLine = cursorAt && cursorAt.startsWith(file + ":") ? lineNumber(cursorAt) : null;

  return html`
    <${Header} ov=${ov} busy=${busy} onRerun=${rerun} colorMode=${colorMode} onColorMode=${changeColorMode} />
    ${newer.length > 0 && html`
      <div class="banner">A newer run of this script was recorded (${whenText(newer[0].started)}).
        <button onClick=${() => openRun(newer[0].id)}>Open it</button></div>`}
    ${message && html`<div class="banner warn" onClick=${() => setMessage(null)}>${message}</div>`}
    ${note && html`<div class="note" role="status">${note}</div>`}
    ${ov.raised && html`<div class="banner warn">${ov.raised[0].toUpperCase() + ov.raised.slice(1)}.</div>`}
    ${ov.analysis.state === "failed" && html`<div class="banner warn">Analysis failed${ov.analysis.error ? `: ${ov.analysis.error}` : ""}</div>`}
    ${ov.analysis.state !== "done" && ov.analysis.state !== "failed" && html`<div class="banner">Analysing the run… findings appear when the checks finish.</div>`}
    <main ref=${mainRef} style=${{ gridTemplateColumns: columns }}>
      <aside class="left">
        <div class="tabs">
          ${[["findings", `Findings (${ov.findings.length})`], ["coverage", "Coverage"], ["runs", "Runs"]].map(([key, label]) => html`
            <button class=${tab === key ? "active" : ""} onClick=${() => setTab(key)}>${label}</button>`)}
        </div>
        <div class="left-body">
          ${diff && html`<${Comparison} diff=${diff} ov=${ov} onJump=${moveTo} onClose=${() => setDiff(null)} />`}
          ${tab === "findings" && (ov.findings.length === 0
            ? html`<p class="muted">${ov.analysis.state === "pending" || ov.analysis.state === "running"
                ? "Running the checks…"
                : Object.values(ov.coverage.checks).some((s) => !s.startsWith("skipped") && !s.startsWith("n/a"))
                ? "No problems found by the checks that ran. Skipped checks are listed under Coverage."
                : "Nothing could be checked; see Coverage for why."}</p>`
            : html`<ul class="findings">${ov.findings.map((f, i) => html`
                ${(i === 0 || ov.findings[i - 1].group !== f.group) && html`
                  <li class="group-heading">${ov.group_titles[f.group] || f.group}</li>`}
                <${FindingCard} finding=${f} selected=${f.id === selected} detail=${f.id === selected ? detail : null}
                                onSelect=${selectFinding} onSource=${(path, line) => { setFile(path); setFocus(line); }}
                                onCompare=${setComparing} onCopy=${(id) => copied(api.copy("finding", id))} />`)}</ul>`)}
          ${tab === "coverage" && html`<${Coverage} coverage=${ov.coverage} groups=${ov.checks_by_group} onGo=${goTo} />`}
          ${tab === "runs" && html`<${Runs} api=${api} ov=${ov} onOpen=${openRun} onCompared=${setDiff}
                                           onBaseline=${(ref) => api.use_baseline(ref).then((done) => (done.error ? setMessage(done.error) : start(done)))} />`}
        </div>
      </aside>
      <${Splitter} onDrag=${dragLeft} onReset=${() => setSizes({ ...sizes, left: null, right: null })} />
      <${Source} api=${api} file=${file} focus=${focus} cursorLine=${cursorLine}
                 findingLine=${finding && finding.at && finding.at.file === file ? finding.at.line : null}
                 findingLines=${severities(ov.findings, file)}
                 shownLine=${shown && shown.file === file ? shown.line : null}
                 onLine=${onLine} onHover=${setHoverLine} onMarked=${setMarked} />
      <${Splitter} onDrag=${dragRight} onReset=${() => setSizes({ ...sizes, left: null, right: null })} />
      <section class="right">
        <div class="circuit-head">
          <select onChange=${(e) => {
                    moveTo(e.target.value, programs.find((p) => p.id === e.target.value).ops);
                    e.target.blur();
                  }}>
            ${programs.map((p) => html`<option value=${p.id} selected=${cursor !== null && p.id === cursor.program}>${p.name || p.id} (${p.num_qubits} qubits, ${p.ops} ops${p.transpiled ? ", transpiled" : ""}${p.executed ? ", executed" : ""})</option>`)}
          </select>
          <${CopyButton} title="Copy the circuit up to the cursor as an image (Qiskit's drawing)" disabled=${!cursor}
                         onCopy=${() => copied(api.copy("circuit", cursor.program, cursor.upto))} />
          <button class="small enlarge" title="Show the circuit over the whole window (Esc closes)"
                  onClick=${() => setFull(true)}>Enlarge</button>
        </div>
        <div class=${`circuit-box ${sizes.circuit ? "sized" : ""}`}
             style=${sizes.circuit ? { height: `${sizes.circuit}px` } : {}}>
        ${view && !view.error && !full && html`
          <${Circuit} view=${view} upto=${cursor.upto} target=${target} hoverLine=${hoverLine}
                      collapsed=${toggles}
                      onPick=${(upto) => moveTo(cursor.program, upto)}
                      onToggle=${(gi) => setCollapsed((all) => {
                        const next = new Set(all[cursor.program] || []);
                        if (next.has(gi)) next.delete(gi); else next.add(gi);
                        return { ...all, [cursor.program]: next };
                      })} />`}
        </div>
        <${Splitter} rows onDrag=${(x, y) => dragCircuit(y)} onReset=${() => setSizes({ ...sizes, circuit: null })} />
        ${cursor && html`
          <${StatePane} program=${cursor.program} upto=${cursor.upto} state=${state}
                        api=${api} dark=${dark}
                        onCopy=${() => copied(api.copy("state", cursor.program, cursor.upto))} />`}
      </section>
    </main>
    ${full && view && !view.error && html`
      <div class="overlay">
        <div class="overlay-head">
          <strong>${view.program.name || view.program.id}</strong>
          <span class="muted">after ${cursor.upto} of ${ops.length} instructions · ← → ↑ ↓ step · click a gate to move there</span>
          <span class="spacer" />
          <button class="small" onClick=${() => setFull(false)}>Close (Esc)</button>
        </div>
        <${Circuit} view=${view} upto=${cursor.upto} target=${target} hoverLine=${hoverLine}
                    collapsed=${toggles}
                    onPick=${(upto) => moveTo(cursor.program, upto)}
                    onToggle=${(gi) => setCollapsed((all) => {
                      const next = new Set(all[cursor.program] || []);
                      if (next.has(gi)) next.delete(gi); else next.add(gi);
                      return { ...all, [cursor.program]: next };
                    })} />
      </div>`}
    ${comparing && html`<${CompareView} api=${api} findingId=${comparing} onClose=${() => setComparing(null)} />`}
    <footer>
      ${cursor && view && !view.error
        ? html`<span>${view.program.name || view.program.id}: after ${cursor.upto} of ${ops.length} instructions${cursor.line ? ` · at ${cursor.line}, which added nothing to this circuit` : currentOp ? ` · last: ${currentOp.name} ${currentOp.at ? `at ${currentOp.at}` : "(made by the transpiler)"}` : ""}</span>`
        : html`<span>No circuit selected</span>`}
      <span class="spacer" />
      <span class="keys">← → instruction · ↑ ↓ line · [ ] skip a function's gates · Home End · drag the bars between panes to resize</span>
    </footer>`;
}

whenReady().then(async (api) => {
  const preference = await api.color_mode().catch(() => ({ mode: "system", revision: 0 }));
  render(html`<${App} api=${api} preference=${preference} />`, document.getElementById("app"));
});
