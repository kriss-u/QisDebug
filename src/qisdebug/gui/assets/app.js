// The qisdebug window. One cursor (a circuit and how many of its
// instructions have been applied) drives all three panes: the findings, the
// source line that added the cursor's instruction, and the circuit with the
// state after it. Run data and the saved color preference come from the bridge.
import { h, render } from "preact";
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "preact/hooks";
import htm from "htm";
import { Circuit } from "./circuit.js";
import { CircuitComparePicker, CompareView } from "./compare.js";
import { CopyButton } from "./copy.js";
import { basename, compareRules, formatted, Location, Qubit, qubitLabels, SourceLink, sourceLocation } from "./format.js";
import { paintSourceSelection, sourceCodeFor, sourceSelectionText } from "./selection.js";
import { Select } from "./select.js";
import { StatePane } from "./state.js";

const html = htm.bind(h);
const WATCH_MS = 3000;
const COLOR_MODES = ["System", "Light", "Dark"].map((label) => ({ label, value: label.toLowerCase() }));
const systemDark = window.matchMedia("(prefers-color-scheme: dark)");
// Below this width (phones, a portrait tablet, a small embedding frame) the
// three panes do not fit side by side, so one is shown at a time.
const narrowWidth = window.matchMedia("(max-width: 899px)");
const PANES = [["left", "Findings"], ["source", "Source"], ["right", "Circuit"]];
document.documentElement.dataset.color = systemDark.matches ? "dark" : "light";

function whenReady() {
  return new Promise((resolve) => {
    if (typeof window.pywebview?.api?.color_mode === "function") resolve(window.pywebview.api);
    else window.addEventListener("pywebviewready", () => resolve(window.pywebview.api), { once: true });
  });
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

function orderFindings(findings) {
  const groups = new Map([...new Set(findings.map((item) => item.group))].map((group, index) => [group, index]));
  return [...findings].sort((left, right) =>
    groups.get(left.group) - groups.get(right.group)
    || Number(left.severity !== "problem") - Number(right.severity !== "problem")
    || compareRules(left.rule, right.rule));
}

const clamp = (value, low, high) => Math.max(low, Math.min(value, high));

function Shortcuts() {
  const dialog = useRef(null);
  const shortcuts = [
    [["←", "→"], "Step through instructions"],
    [["↑", "↓"], "Jump between source lines"],
    [["[", "]"], "Jump between functions"],
    [["Shift+F"], "Fold or unfold all groups in the circuit"],
    [["Home", "End"], "Start or end of the circuit"],
    [["Page Up", "Page Down"], "Scroll the source"],
  ];
  return html`
    <button class="shortcut-help" type="button" aria-label="Keyboard shortcuts" title="Keyboard shortcuts"
            aria-haspopup="dialog" onClick=${() => dialog.current.showModal()}>?</button>
    <dialog class="shortcut-dialog" ref=${dialog} aria-labelledby="shortcut-title"
            onClick=${(event) => { if (event.target === event.currentTarget) dialog.current.close(); }}>
      <div class="shortcut-content">
        <div class="shortcut-heading">
          <h2 id="shortcut-title">Keyboard shortcuts</h2>
          <button class="shortcut-close" type="button" aria-label="Close keyboard shortcuts"
                  onClick=${() => dialog.current.close()}>×</button>
        </div>
        <dl>${shortcuts.map(([keys, description]) => html`
          <dt>${keys.map((key) => html`<kbd>${key}</kbd>`)}</dt><dd>${description}</dd>`)}</dl>
      </div>
    </dialog>`;
}

function FoldAllButton({ allFolded, disabled, onClick }) {
  const label = allFolded ? "Unfold all" : "Fold all";
  return html`<button class="small fold-all" type="button" disabled=${disabled}
                      title=${label + " groups (Shift+F)"} aria-keyshortcuts="Shift+F"
                      onClick=${onClick}>${label}</button>`;
}

// A bar between two panes. Dragging it reports the pointer's position until
// the button is released; double-clicking puts the panes back.
function Splitter({ rows, onDrag, onReset }) {
  const start = (event) => {
    if (event.button !== 0) return;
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
    bar.classList.add("dragging");
    const stop = () => {
      document.body.classList.remove(dragging);
      bar.classList.remove("dragging");
      bar.removeEventListener("pointermove", move);
      bar.removeEventListener("pointerup", stop);
      bar.removeEventListener("pointercancel", stop);
      bar.removeEventListener("lostpointercapture", stop);
    };
    bar.addEventListener("pointermove", move);
    bar.addEventListener("pointerup", stop);
    bar.addEventListener("pointercancel", stop);
    bar.addEventListener("lostpointercapture", stop);
  };
  return html`<div class=${`splitter ${rows ? "rows" : "cols"}`} onPointerDown=${start} onDblClick=${onReset}
                   title="Drag to resize; double-click to reset" />`;
}

const lineNumber = (at) => (at ? Number(at.slice(at.lastIndexOf(":") + 1)) || 0 : 0);

// A folded group is one step. Entering it inspects the state after its last instruction.
function stepInstruction(groups, collapsed, upto, direction) {
  if (!collapsed?.size) return upto + direction;
  const folded = groups.filter((_, index) => collapsed.has(index));
  const current = folded.find((g) => g.op_start <= upto - 1 && upto - 1 <= g.op_end);
  if (direction < 0) return current?.op_start ?? upto - 1;
  const nextOp = current ? current.op_end + 1 : upto;
  const following = folded.find((g) => g.op_start <= nextOp && nextOp <= g.op_end);
  return following ? following.op_end + 1 : nextOp + 1;
}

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

// The title bar carries the QisDebug name. The header holds the run and its controls.
function Header({ ov, busy, onRerun, colorMode, onColorMode }) {
  const analysing = ov.analysis.state === "pending" || ov.analysis.state === "running";
  return html`
    <header>
      <span class="run-title" title=${`${ov.run_id}\n${ov.path}`}>
        <span class="run-script" title=${ov.script}>${ov.script ? basename(ov.script) : "Untitled run"}</span>
        <span class="run-when">${whenText(ov.started)}</span>
      </span>
      <span class="spacer" />
      ${analysing
        ? html`<span class="pill">Analysing…</span>`
        : html`<span class="run-verdict"><${Verdict} analysis=${ov.analysis.state} problems=${ov.problems} warnings=${ov.warnings} ignored=${ov.ignored} /></span>`}
      <button class="rerun" disabled=${busy || !ov.can_rerun} title=${ov.rerun_refused || "run the script again with qisdebug run"}
              onClick=${onRerun}>${busy ? "Running…" : "Rerun"}</button>
      <div class="color-mode"><span>Color mode</span>
        <${Select} id="color-mode" label="Color mode" value=${colorMode} options=${COLOR_MODES} onChange=${onColorMode} />
      </div>
      <${Shortcuts} />
    </header>`;
}

function FindingCard({ finding, selected, expanded, showFile, labels, onToggle, onLocate, onSource, onCompare, onCopy }) {
  const context = { file: finding.at?.file, onGo: onSource, qubits: labels };
  const evidence = Object.entries(finding.evidence)
    .filter(([, v]) => v !== null && !(Array.isArray(v) && v.length === 0));
  return html`
    <li class=${`finding ${finding.severity} ${selected ? "selected" : ""}`}>
      <div class="finding-head">
        <button class="finding-toggle" aria-expanded=${expanded} aria-controls=${`detail-${finding.id}`}
                onClick=${() => onToggle(finding)}>
          <span class="disclosure-chevron" aria-hidden="true"></span>
          <span class="check-title">${formatted(finding.title, showFile, { qubits: labels })}</span>
        </button>
        <${CopyButton} title="Copy the finding as text" onCopy=${() => onCopy(finding.id)} />
      </div>
      <div class="finding-meta">
        <span class="finding-severity">${finding.severity === "warning" ? "Warning" : "Problem"}</span>
        <${SourceLink} at=${finding.at} showFile=${showFile} onGo=${() => onLocate(finding)} />
      </div>
      <p class="finding-message">${formatted(finding.message, showFile, context)}</p>
      <div class="finding-detail" id=${`detail-${finding.id}`} hidden=${!expanded}>
        ${expanded && html`
            <dl>
              <dt>Check</dt><dd><code class="check-id">${finding.rule}</code></dd>
              ${evidence.map(([k, v]) => html`<dt>${k.replaceAll("_", " ")}</dt><dd>${
              Number.isInteger(v) && ["qubit", "ancilla", "partner"].includes(k)
                ? html`<${Qubit} index=${v} labels=${labels} />` : formatted(short(v), showFile, { qubits: labels })
              }</dd>`)}
            </dl>
          ${finding.next_step && html`<p class="next-step">${formatted(finding.next_step, showFile, context)}</p>`}
          ${finding.target && finding.target.compared_with && html`
            <button class="small" onClick=${() => onCompare(finding.id)}>
              Compare with ${finding.target.compared_with.label} side by side</button>`}
          ${finding.related.length > 0 && html`
            <p class="related">Related lines
              ${finding.related.map((r) => html`<${SourceLink} at=${r} showFile=${showFile} onGo=${onSource} />`)}
            </p>`}`}
      </div>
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

function Coverage({ coverage, groups, showFile, onGo }) {
  const [opened, setOpened] = useState(new Set());
  const toggle = (rule) => setOpened((all) => {
    const next = new Set(all);
    if (next.has(rule)) next.delete(rule); else next.add(rule);
    return next;
  });
  const gaps = Object.entries(coverage.hooks).filter(([, attached]) => !attached);
  return html`
    <div class="coverage">
      ${groups.map((group) => html`
        <h4 class="group-heading">${group.title}</h4>
        <ul class="checks">
          ${[...group.checks].sort((left, right) => compareRules(left.rule, right.rule)).map((row) => html`
            <li class=${`check ${statusKind(row.status)} ${opened.has(row.rule) ? "open" : ""}`}>
              <button class="check-head" aria-expanded=${opened.has(row.rule)} onClick=${() => toggle(row.rule)}>
                <span class="disclosure-chevron" aria-hidden="true"></span>
                <span class="rule">${row.rule}</span>
                <span class="check-name">
                  <span class="check-title">${formatted(row.title, showFile)}</span>
                  ${statusDetail(row.status) && html`<span class="status-detail">${formatted(statusDetail(row.status), showFile)}</span>`}
                </span>
                <span class="status">${statusKind(row.status)}</span>
              </button>
              ${opened.has(row.rule) && html`
                <div class="check-body">
                  <p>${formatted(row.summary, showFile)}</p>
                  <p class="muted">${STATUS_MEANINGS[statusKind(row.status)] || ""}</p>
                  ${row.places.length > 0
                    ? html`<div class="places">${row.places.map((at) => html`
                        <${SourceLink} at=${at} showFile=${showFile} onGo=${onGo} />`)}</div>`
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

function Runs({ api, ov, onOpen, onCompared, onBaseline, onTrashed }) {
  const [list, setList] = useState(null);
  const [marked, setMarked] = useState(new Set());
  const [trashing, setTrashing] = useState(false);
  const dialog = useRef(null);
  const eligible = (list?.runs ?? []).filter((run) => run.path !== list.current);
  const selected = eligible.filter((run) => marked.has(run.id));
  const count = selected.length;
  const allSelected = count > 0 && count === eligible.length;
  // Listed again when the open run is analysed anew (a new baseline), not only when it changes.
  useEffect(() => {
    let live = true;
    api.runs().then((reply) => live && setList(reply));
    return () => { live = false; };
  }, [ov.path, ov.baseline, ov.problems, ov.warnings]);
  useEffect(() => setMarked(new Set()), [ov.path]);
  useLayoutEffect(() => {
    const trashKey = (event) => {
      if (!["Backspace", "Delete"].includes(event.key) || !count || trashing || dialog.current?.open
          || event.altKey || event.ctrlKey || event.metaKey
          || event.target.isContentEditable || event.target.closest?.('textarea, input:not([type="checkbox"])')) return;
      event.preventDefault();
      dialog.current?.showModal();
    };
    window.addEventListener("keydown", trashKey);
    return () => window.removeEventListener("keydown", trashKey);
  }, [count, trashing]);
  if (list === null) return html`<p class="muted">Listing runs…</p>`;
  if (list.error) return html`<p class="muted">${list.error}</p>`;
  const toggle = (id, checked) => setMarked((previous) => {
    const next = new Set(previous);
    if (checked) next.add(id);
    else next.delete(id);
    return next;
  });
  const moveToTrash = async () => {
    setTrashing(true);
    try {
      const result = await api.trash_runs(selected.map((run) => run.id));
      if (!result.error) {
        setList(result);
        setMarked(new Set());
      }
      dialog.current?.close();
      onTrashed(result);
    } catch {
      dialog.current?.close();
      onTrashed({ error: "Could not move the selected runs to trash." });
    } finally {
      setTrashing(false);
    }
  };
  const externalBaseline = ov.baseline && !list.runs.some((run) => run.path === ov.baseline);
  return html`
    ${externalBaseline && html`<p class="baseline-note">Baseline <code class="inline">${basename(ov.baseline)}</code></p>`}
    <div class="run-tools">
      <button type="button" class="small select-all-runs" disabled=${!eligible.length || trashing}
              onClick=${() => setMarked(new Set(allSelected ? [] : eligible.map((run) => run.id)))}>
        ${allSelected ? "Clear selection" : "Select all"}
      </button>
      ${count > 0 && html`<span>${count} selected</span>`}
      <button type="button" class="small run-trash" disabled=${!count || trashing}
              title="Move selected runs to trash (Backspace)" aria-keyshortcuts="Backspace Delete"
              onClick=${() => dialog.current.showModal()}>Move to trash</button>
    </div>
    <dialog class="run-trash-dialog" aria-labelledby="run-trash-title" ref=${dialog}
            onCancel=${(event) => { if (trashing) event.preventDefault(); }}>
      <h2 id="run-trash-title">Move ${count} ${count === 1 ? "run" : "runs"} to trash?</h2>
      <p>Recordings can be recovered from ${list.trash_recovery}.</p>
      <div class="dialog-actions">
        <button type="button" autofocus disabled=${trashing} onClick=${() => dialog.current.close()}>Cancel</button>
        <button type="button" class="run-trash" disabled=${trashing} onClick=${moveToTrash}>
          ${trashing ? "Moving…" : "Move to trash"}
        </button>
      </div>
    </dialog>
    <ul class="runs">
      ${list.runs.map((r) => {
        const current = r.path === list.current;
        const isBaseline = Boolean(ov.baseline) && ov.baseline === r.path;
        return html`
          <li key=${r.id} class=${`run ${current ? "current" : ""}`} title=${r.id}>
            <div class="run-top">
              <input class="run-select" type="checkbox" checked=${!current && marked.has(r.id)}
                     aria-label=${`Select run ${r.id}`} disabled=${current || trashing}
                     title=${current ? "Open a different run to move this one to trash" : undefined}
                     onChange=${(event) => toggle(r.id, event.currentTarget.checked)} />
              <div class="run-identity">
                <strong class="run-when">${whenText(r.started)}</strong>
                ${r.script && r.script !== ov.script && html`
                  <span class="run-script" title=${r.script}>${basename(r.script)}</span>`}
              </div>
              ${current
                ? html`<span class="pill accent">Currently open</span>`
                : html`<button class="run-open" onClick=${() => onOpen(r.id)}>Open</button>`}
            </div>
            <div class="run-verdict">
              <${Verdict} ...${r} />
              ${isBaseline && html`<span class="pill">Baseline</span>`}
            </div>
            ${!current && html`
              <div class="run-actions">
                <button class="run-action" onClick=${() => onCompared(r)}>Compare</button>
                ${!isBaseline && html`<button class="run-action run-baseline" onClick=${() => onBaseline(r.id)}>Use as baseline</button>`}
              </div>`}
          </li>`;
      })}
    </ul>`;
}

function Comparison({ diff, ov, circuitLabels, showFile, onJump, onClose }) {
  const other = diff.other || {};
  const entryLocation = (entry) => {
    const [rule, ...position] = entry.split(" ");
    return html`${rule} <${Location} at=${position.join(" ")} showFile=${showFile} />`;
  };
  const instruction = (op, at) => op
    ? html`<code class="inline">${op.name}${op.params.length ? `(${op.params.join(", ")})` : ""}</code>
        <${Location} at=${at} showFile=${showFile} />`
    : "No instruction";
  return html`
    <div class="comparison">
      <div class="comparison-head">
        <div class="comparison-runs">
          <span class="muted">Comparing</span>
          <span><strong>this run</strong> <span class="muted">${whenText(ov.started)}</span></span>
          <span class="arrow">→</span>
          <span><strong>${other.script && other.script !== ov.script ? basename(other.script) : "other run"}</strong> <span class="muted">${whenText(other.started)}</span></span>
        </div>
        <button class="small" onClick=${onClose}>Close</button>
      </div>
      ${diff.loading || diff.error ? html`<p class="muted" role="status">${diff.error || "Comparing runs…"}</p>` : html`
      ${(diff.findings_only_in_a.length > 0 || diff.findings_only_in_b.length > 0) && html`
        <div class="comparison-findings">
          ${[...diff.findings_only_in_a].sort(compareRules).map((k) => html`<span class="pill good">Finding gone ${entryLocation(k)}</span>`)}
          ${[...diff.findings_only_in_b].sort(compareRules).map((k) => html`<span class="pill problem">New finding ${entryLocation(k)}</span>`)}
        </div>`}
      ${diff.programs.length === 0 && !diff.only_in_a.length && !diff.only_in_b.length
          && html`<p class="muted">${diff.compared_circuits
            ? "No differences in the compared circuits." : "No recorded circuits to compare."}</p>`}
      ${diff.only_in_a.length > 0 && html`<p>Only in this run <code>${diff.only_in_a.join(", ")}</code></p>`}
      ${diff.only_in_b.length > 0 && html`<p>Only in the other run <code>${diff.only_in_b.join(", ")}</code></p>`}
      ${diff.programs.map((p) => html`
        <div class="diff-entry">
          <div class="diff-name">
            <strong>${circuitLabels.get(p.program_a) || p.name || p.program_a}</strong>
          </div>
          ${p.first_divergent_op !== null && html`
            <div class="diff-first">
              <div><span class="muted">This run</span> ${p.change?.kind === "insert" ? "Before " : ""}
                ${p.op_a ? html`<button class="location-action" onClick=${() =>
                  onJump(p.program_a, p.op_a.index + Number(p.change?.kind !== "insert"), p.at_a)
                }>${instruction(p.op_a, p.at_a)}</button>` : instruction(null, null)}</div>
              <div><span class="muted">Other run</span> ${p.change?.kind === "delete" ? "Before " : ""}
                ${instruction(p.op_b, p.at_b)}</div>
            </div>`}
          ${p.counts_total_variation !== null && html`
            <div class="muted">Outcome distance ${(p.counts_total_variation * 100).toFixed(1)}%</div>
            ${p.outcome_deltas.map(([bits, a, b]) => html`<div class="num diff-outcome">
              <code>${bits}</code> ${(a * 100).toFixed(1)}% → ${(b * 100).toFixed(1)}%
            </div>`)}`}
          </div>`)}
      `}
    </div>`;
}

const SOURCE_MARKERS = {
  instruction: "Gate or instruction",
  measurement: "Measurement",
};

function SourceMarker({ kind }) {
  return html`<svg class=${`source-marker ${kind}`} viewBox="0 0 16 16" aria-hidden="true">
    ${kind === "measurement"
      ? html`<rect x="2" y="2" width="12" height="12" /><path d="M 4.5 10.5 A 3.5 3.5 0 0 1 11.5 10.5 M 8 10.5 L 10.75 6.75" />`
      : html`<path d="M 1 8 H 4 M 12 8 H 15" /><rect x="4" y="3" width="8" height="10" />`}
  </svg>`;
}

function SourceTabs({ files, active, onFile }) {
  const strip = useRef(null);
  useLayoutEffect(() => {
    const row = strip.current;
    const tab = row.children[active];
    const visible = row.getBoundingClientRect();
    const bounds = tab.getBoundingClientRect();
    if (active === 0) {
      row.scrollLeft = 0;
    } else if (bounds.left < visible.left || bounds.width > row.clientWidth) {
      row.scrollLeft += Math.floor(bounds.left - visible.left);
    } else if (bounds.right > visible.right) {
      row.scrollLeft += Math.ceil(bounds.right - visible.right);
    }
  }, [active, files]);

  const navigate = (event) => {
    const next = {
      ArrowLeft: (active + files.length - 1) % files.length,
      ArrowRight: (active + 1) % files.length,
      Home: 0,
      End: files.length - 1,
    }[event.key];
    if (next === undefined || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
    event.preventDefault();
    event.stopPropagation();
    onFile(files[next]);
    strip.current.children[next].focus({ preventScroll: true });
  };
  return html`<div class="tabs source-tabs" role="tablist" aria-label="Source files" ref=${strip} onKeyDown=${navigate}>
    ${files.map((path, index) => {
      const name = basename(path);
      return html`<button type="button" role="tab" key=${path} id=${`source-tab-${index}`} title=${path}
                          class=${index === active ? "active" : ""} aria-selected=${index === active}
                          aria-controls="source-content" tabIndex=${index === active ? 0 : -1}
                          onClick=${() => onFile(path)}>
        ${files.some((other) => other !== path && basename(other) === name) ? path : name}
      </button>`;
    })}
  </div>`;
}

function Source({ api, run, files, file, focus, visible, findingLine, findingLines, cursorLine, shownLine, hoveredLine, onLine, onHover, onMarked, onFile }) {
  const [text, setText] = useState(null);
  const body = useRef(null);
  useEffect(() => {
    setText(null);
    onMarked([]);
    if (!file) return;
    let live = true;
    api.source(file).then((reply) => {
      if (!live) return;
      setText(reply);
      onMarked(reply.error ? [] : reply.lines.filter((l) => l.marked).map((l) => l.number));
    });
    return () => { live = false; };
  }, [file, run]);
  useEffect(() => {
    if (!focus || focus.file !== text?.file) return;
    const row = body.current?.querySelector(`[data-line="${focus.line}"]`);
    if (row) row.scrollIntoView({ block: "center" });
  }, [text, focus, visible]);
  useEffect(() => {
    if (body.current) return paintSourceSelection(body.current);
  }, [text]);
  const reading = file && text === null;
  const multiple = files.length > 1;
  const active = Math.max(files.indexOf(file), 0);
  return html`
    <section class="source" aria-label="Source">
      <div class=${multiple ? "source-head with-file-tabs" : "source-head"}>
        ${multiple ? html`<${SourceTabs} files=${files} active=${active} onFile=${onFile} />` : html`<strong>Source</strong>`}
        ${text?.changed_since_run && html`<span class="warn">Changed since recording</span>`}
        ${text?.missing && html`<span class="warn">Source unavailable</span>`}
      </div>
      <div class="source-content" id="source-content" role=${multiple ? "tabpanel" : undefined}
           aria-labelledby=${multiple ? `source-tab-${active}` : undefined}>
      ${(!file || reading || text?.error) && html`<p class="source-status muted">${text?.error || (reading ? "Reading source…" : "No source recorded.")}</p>`}
      ${file && text && !text.error && html`
      <div class="code" ref=${body}><div class="source-lines">
        ${text.lines.map((line, i) => {
          const active = line.marked || findingLines[line.number];
          const kinds = text.instruction_kinds?.[line.number] || [];
          const markerLabel = kinds.map((kind) => SOURCE_MARKERS[kind]).join(", ");
          const lineLabel = `Go to line ${line.number}${markerLabel ? ` (${markerLabel})` : ""}`;
          return html`<div id=${`source-line-${line.number}`} data-line=${line.number}
                 class=${["line", active ? "active" : "", line.number === cursorLine ? "cursor" : "",
                          findingLines[line.number] ? `finding-${findingLines[line.number]}` : "",
                          line.number === findingLine ? "finding-line" : "",
                          line.number === shownLine ? "shown-line" : "",
                          line.number === hoveredLine ? "gate-hover" : ""].join(" ")}
                 onClick=${active ? () => onLine(line.number) : undefined}
                 onMouseEnter=${line.marked ? () => onHover(`${file}:${line.number}`) : undefined}
                 onMouseLeave=${line.marked ? () => onHover(null) : undefined}>
              <span class="number">
                ${kinds.length > 0 && html`<span class="source-markers" aria-hidden="true">
                  ${kinds.map((kind) => html`<${SourceMarker} kind=${kind} />`)}
                </span>`}
                <span aria-hidden=${active ? "true" : undefined}>${line.number}</span>
                ${active && html`<button class="number-action" aria-label=${lineLabel} title=${markerLabel || undefined}></button>`}
              </span>
              <span class="text" dangerouslySetInnerHTML=${{ __html: text.html[i] || "" }} />
            </div>`;
        })}
      </div></div>`}
      </div>
      ${text?.instruction_kinds && Object.keys(text.instruction_kinds).length > 0 && html`
        <div class="source-key" role="group" aria-label="Source markers">
          ${Object.entries(SOURCE_MARKERS).map(([kind, label]) => html`
            <span><${SourceMarker} kind=${kind} />${label}</span>`)}
        </div>`}
    </section>`;
}

function App({ api, preference }) {
  const [colorMode, setColorMode] = useState(preference.mode);
  const [prefersDark, setPrefersDark] = useState(systemDark.matches);
  const dark = colorMode === "dark" || (colorMode === "system" && prefersDark);
  const colorRevision = useRef(preference.revision);
  const [ov, setOv] = useState(null);
  const qubitsByProgram = useMemo(() => new Map((ov?.programs || []).flatMap((program) => {
    const qregs = ov.qubit_registers?.[program.id];
    return qregs ? [[program.id, qubitLabels({ ...program, qregs })]] : [];
  })), [ov]);
  const [cursor, setCursor] = useState(null);
  const [views, setViews] = useState({});
  const [state, setState] = useState(null);
  const [selected, setSelected] = useState(null);
  const [expanded, setExpanded] = useState(null);
  const [tab, setTab] = useState("findings");
  const [file, setFile] = useState(null);
  const [focus, setFocus] = useState(null);
  const [hoverLine, setHoverLine] = useState(null);
  const [hoveredGate, setHoveredGate] = useState(null);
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
  const [sourceChanged, setSourceChanged] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState(null);
  const [narrow, setNarrow] = useState(narrowWidth.matches);
  const [pane, setPane] = useState("left");

  useEffect(() => {
    const match = () => setNarrow(narrowWidth.matches);
    narrowWidth.addEventListener("change", match);
    match();
    return () => narrowWidth.removeEventListener("change", match);
  }, []);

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
  // Lines in the open file that added instructions, and
  // the line ↑ ↓ last went to while its cursor move is still on its way.
  const [marked, setMarked] = useState([]);
  const pending = useRef(null);
  const moveRequest = useRef(0);
  useEffect(() => { pending.current = null; setShown(null); }, [cursor]);

  const view = cursor && views[cursor.program];
  const ops = view && !view.error ? view.ops : [];
  const groupCount = view && !view.error ? view.groups.length : 0;
  const currentOp = cursor && cursor.upto > 0 ? ops[cursor.upto - 1] : null;

  const start = (overview) => {
    if (overview.error) { setMessage(overview.error); return; }
    const findings = orderFindings(overview.findings);
    setOv({ ...overview, findings });
    generation.current += 1;
    if (overview.analysis.state === "pending" || overview.analysis.state === "running") {
      api.analyse().then((done) => (done.error ? setMessage(done.error) : start(done)));
    }
    loaded.current = new Map();
    setViews({});
    setCursor(null);
    setSelected(null);
    setExpanded(null);
    setDiff(null);
    setNewer([]);
    setSourceChanged(false);
    setHoverLine(null);
    setHoveredGate(null);
    setCollapsed({});
    const first = findings.find((f) => f.target) || null;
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
    const onDown = (event) => {
      down = event.button === 0 ? { x: event.clientX, y: event.clientY, code: sourceCodeFor(event.target) } : null;
      swallow = false;
    };
    const onUp = (event) => {
      if (event.button !== 0) return;
      const start = down;
      down = null;
      if (!start || Math.hypot(event.clientX - start.x, event.clientY - start.y) <= 3) return;
      const selection = window.getSelection();
      const text = start.code ? sourceSelectionText(selection, start.code) : selection?.toString();
      if (!text || (!start.code && !text.trim())) return;
      swallow = true;
      copied(api.copy("selection", text));
    };
    const onCopy = (event) => {
      const selection = window.getSelection();
      const code = sourceCodeFor(selection?.anchorNode);
      const text = sourceSelectionText(selection, code);
      if (!text || !event.clipboardData) return;
      event.clipboardData.setData("text/plain", text);
      event.preventDefault();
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
    window.addEventListener("copy", onCopy);
    return () => {
      window.removeEventListener("mousedown", onDown, true);
      window.removeEventListener("mouseup", onUp, true);
      window.removeEventListener("click", onClick, true);
      window.removeEventListener("copy", onCopy);
    };
  }, []);

  useEffect(() => {
    if (!ov) return undefined;
    let active = true;
    const watch = () => api.watch_runs().then((reply) => {
      if (!active || reply.error) return;
      setNewer(reply.newer || []);
      setSourceChanged(Boolean(reply.source_changed));
    });
    watch();
    const timer = setInterval(watch, WATCH_MS);
    return () => { active = false; clearInterval(timer); };
  }, [ov && ov.path]);

  const ensureView = (program) => {
    const cache = loaded.current;
    if (!cache.has(program)) {
      cache.set(program, api.program(program).then((v) => {
        if (loaded.current === cache) setViews((all) => ({ ...all, [program]: v }));
        return v;
      }));
    }
    return cache.get(program);
  };

  const showSource = ({ file, line }) => {
    setFile(file);
    setFocus({ file, line });
  };

  // ``line`` puts the cursor on a finding's line at that point, rather
  // than on the line of the last instruction applied.
  const moveTo = (program, upto, line = null) => {
    const asked = generation.current;
    const request = ++moveRequest.current;
    ensureView(program).then((v) => {
      if (asked !== generation.current || request !== moveRequest.current) return;
      if (v.error) { setMessage(v.error); return; }
      const bounded = Math.max(0, Math.min(upto, v.ops.length));
      setCursor({ program, upto: bounded, line });
      const op = bounded > 0 ? v.ops[bounded - 1] : v.ops[0];
      const location = sourceLocation(line || op?.at);
      if (location) showSource(location);
    });
  };

  useEffect(() => {
    if (!cursor) return;
    setState(null);
    let live = true;
    api.state(cursor.program, cursor.upto, 16).then((s) => live && setState(s));
    return () => { live = false; };
  }, [cursor && cursor.program, cursor && cursor.upto]);

  const selectFinding = (finding, expand = true) => {
    setSelected(finding.id);
    if (expand) setExpanded(finding.id);
    if (finding.target) {
      ensureView(finding.target.program).then((v) => {
        const stop = !v.error && v.stops.find((s) => s.finding === finding.id);
        if (stop) moveTo(v.program.id, stop.upto, stop.at);
      });
    }
    if (finding.at) showSource(finding.at);
  };

  // Go to a line a check examined: as a click in the source when the cursor
  // can stand there (a finding, or a line that built gates), else show it.
  const goTo = (at) => {
    const location = sourceLocation(at);
    if (!location) return;
    setPane("source");
    const { file: path, line } = location;
    const here = ov.findings.find((f) => f.at && f.at.file === path && f.at.line === line);
    if (here) { selectFinding(here); return; }
    showSource(location);
    api.ops_at(at).then((reply) => {
      if (reply.chosen) moveTo(reply.chosen.program, reply.chosen.op_end + 1);
      else setShown({ file: path, line });
    });
  };

  const inspectLine = (line) => {
    api.ops_at(`${file}:${line}`).then((reply) => {
      if (reply.error) { setMessage(reply.error); return; }
      if (reply.chosen) {
        const { program, op_end } = reply.chosen;
        // Reveal a destination inside a folded function before moving to it.
        ensureView(program).then((found) => {
          if (found.error) { setMessage(found.error); return; }
          const group = found.groups.findIndex((entry) => op_end >= entry.op_start && op_end <= entry.op_end);
          if (group >= 0) toggleGroup(program, group, false);
          moveTo(program, op_end + 1);
        });
      }
    });
  };

  const onLine = (line) => {
    const here = ov.findings.find((f) => f.at && f.at.file === file && f.at.line === line);
    if (here) selectFinding(here);
    else inspectLine(line);
  };

  const toggleGroup = (program, group, fold) => setCollapsed((all) => {
    const next = new Set(all[program] || []);
    if (fold ?? !next.has(group)) next.add(group); else next.delete(group);
    return { ...all, [program]: next };
  });

  const toggleAllGroups = () => {
    if (!cursor || !groupCount) return;
    const { program } = cursor;
    setCollapsed((all) => {
      const next = all[program]?.size === groupCount ? new Set() : new Set(view.groups.keys());
      return { ...all, [program]: next };
    });
  };

  const rerun = () => {
    setBusy(true);
    setMessage(null);
    api.rerun().then((reply) => { setBusy(false); start(reply); });
  };

  const openRun = (ref) => api.open_run(ref).then(start);

  const compareRun = (other) => {
    const request = Symbol();
    setDiff({ other, loading: true, request });
    const deliver = (reply) => setDiff((current) => current?.request === request ? { ...reply, other } : current);
    api.compare(other.id).then(deliver).catch(() => deliver({ error: "Could not compare the runs." }));
  };

  const runsTrashed = (result) => {
    if (result.error) { setMessage(result.error); return; }
    setDiff(null);
    setOv((current) => ({ ...current, baseline: result.baseline }));
    if (result.errors.length) setMessage(result.errors.join(". "));
    else setMessage(null);
  };

  useLayoutEffect(() => {
    const onKey = (event) => {
      if (comparing || document.querySelector("dialog[open]") || !cursor || !view || view.error
          || ["INPUT", "TEXTAREA"].includes(event.target.tagName)) return;
      if (event.key === "Escape" && full) { setFull(false); return; }
      if (event.key === "F" && !event.ctrlKey && !event.metaKey && !event.altKey) {
        event.preventDefault();
        if (!event.repeat) toggleAllGroups();
        return;
      }
      const n = ops.length;
      const code = document.querySelector(".source .code");
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        // ↑ ↓ go to the next clickable line in the file (with gates or a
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
      const folded = collapsed[cursor.program];
      const moves = {
        ArrowRight: () => ({ upto: stepInstruction(view.groups, folded, cursor.upto, 1) }),
        ArrowLeft: () => ({ upto: stepInstruction(view.groups, folded, cursor.upto, -1) }),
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
  }, [cursor, view, file, marked, ov, full, comparing, collapsed]);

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
  const gateFindings = ov.findings.flatMap(({ target, severity }) => (
    target && cursor && target.program === cursor.program && target.op_start !== null
      ? [{ start: target.op_start, end: target.op_end ?? target.op_start, severity }] : []
  )).sort((a, b) => Number(a.severity === "warning") - Number(b.severity === "warning"));
  const programs = ov.programs.filter((p) => p.ops > 0);
  const names = programs.map((p) => p.name || p.id);
  const circuitLabels = new Map(programs.map((p, i) => {
    const name = names[i];
    const label = names.indexOf(name) === names.lastIndexOf(name) ? name : `${name} (${p.id})`;
    return [p.id, label];
  }));
  const toggles = cursor ? (collapsed[cursor.program] || new Set()) : new Set();
  const allFolded = groupCount > 0 && toggles.size === groupCount;
  const cursorAt = sourceLocation((cursor && cursor.line) || (currentOp && currentOp.at));
  const hoveredAt = sourceLocation(hoveredGate);
  const showFile = ov.files.length > 1;
  const circuitName = cursor && circuitLabels.get(cursor.program);

  return html`
    <${Header} ov=${ov} busy=${busy} onRerun=${rerun}
               colorMode=${colorMode} onColorMode=${changeColorMode} />
    ${newer.length > 0 && html`
      <div class="banner">A newer run of this script was recorded (${whenText(newer[0].started)}).
        <button onClick=${() => openRun(newer[0].id)}>Open it</button></div>`}
    ${!newer.length && sourceChanged && !busy && ov.can_rerun && html`
      <div class="banner">Source changed since this run. <button onClick=${rerun}>Rerun script</button></div>`}
    ${message && html`<div class="banner warn" onClick=${() => setMessage(null)}>${message}</div>`}
    ${note && html`<div class="note" role="status">${note}</div>`}
    ${ov.raised && html`<div class="banner warn">${ov.raised[0].toUpperCase() + ov.raised.slice(1)}.</div>`}
    ${ov.analysis.state === "failed" && html`<div class="banner warn">Analysis failed${ov.analysis.error ? `: ${ov.analysis.error}` : ""}</div>`}
    ${ov.analysis.state !== "done" && ov.analysis.state !== "failed" && html`<div class="banner">Analysing the run… findings appear when the checks finish.</div>`}
    ${narrow && html`
      <nav class="tabs pane-switch" aria-label="Panes">
        ${PANES.map(([key, label]) => html`
          <button class=${pane === key ? "active" : ""} aria-pressed=${pane === key} onClick=${() => setPane(key)}>${label}</button>`)}
      </nav>`}
    <main ref=${mainRef} class=${narrow ? `narrow show-${pane}` : ""}
          style=${narrow ? {} : { gridTemplateColumns: columns }}>
      <aside class="left">
        <div class="tabs">
          ${[["findings", `Findings (${ov.findings.length})`], ["coverage", "Coverage"], ["runs", "Runs"]].map(([key, label]) => html`
            <button class=${tab === key ? "active" : ""} aria-pressed=${tab === key} onClick=${() => setTab(key)}>${label}</button>`)}
        </div>
        <div class="left-body">
          ${diff && tab === "runs" && html`<${Comparison} diff=${diff} ov=${ov} circuitLabels=${circuitLabels}
            showFile=${showFile || Boolean(diff.other?.script && diff.other.script !== ov.script)}
            onJump=${moveTo} onClose=${() => setDiff(null)} />`}
          ${tab === "findings" && (ov.findings.length === 0
            ? html`<p class="muted">${ov.analysis.state === "pending" || ov.analysis.state === "running"
                ? "Running the checks…"
                : Object.values(ov.coverage.checks).some((s) => !s.startsWith("skipped") && !s.startsWith("n/a"))
                ? "No problems found by the checks that ran. Skipped checks are listed under Coverage."
                : "Nothing could be checked; see Coverage for why."}</p>`
            : html`<ul class="findings">${ov.findings.map((f, i) => html`
                ${(i === 0 || ov.findings[i - 1].group !== f.group) && html`
                  <li class="group-heading">${ov.group_titles[f.group] || f.group}</li>`}
                <${FindingCard} key=${f.id} finding=${f} selected=${f.id === selected} expanded=${f.id === expanded} showFile=${showFile}
                                labels=${f.target?.compared_with ? undefined : qubitsByProgram.get(f.target?.program)}
                                onToggle=${(item) => item.id === expanded ? setExpanded(null) : selectFinding(item)}
                                onLocate=${(item) => { setPane("source"); selectFinding(item, false); }} onSource=${goTo}
                                onCompare=${setComparing} onCopy=${(id) => copied(api.copy("finding", id))} />`)}</ul>`)}
          ${tab === "coverage" && html`<${Coverage} coverage=${ov.coverage} groups=${ov.checks_by_group} showFile=${showFile} onGo=${goTo} />`}
          ${tab === "runs" && html`<${Runs} api=${api} ov=${ov} onOpen=${openRun} onCompared=${compareRun} onTrashed=${runsTrashed}
                                           onBaseline=${(ref) => api.use_baseline(ref).then((done) => (done.error ? setMessage(done.error) : start(done)))} />`}
        </div>
      </aside>
      <${Splitter} onDrag=${dragLeft} onReset=${() => setSizes({ ...sizes, left: null, right: null })} />
      <${Source} api=${api} run=${ov.path} files=${ov.files} file=${file} focus=${focus}
                 visible=${!narrow || pane === "source"}
                 cursorLine=${cursorAt?.file === file ? cursorAt.line : null}
                 hoveredLine=${hoveredAt?.file === file ? hoveredAt.line : null}
                 findingLine=${finding && finding.at && finding.at.file === file ? finding.at.line : null}
                 findingLines=${severities(ov.findings, file)}
                 shownLine=${shown && shown.file === file ? shown.line : null}
                 onLine=${onLine} onHover=${setHoverLine} onMarked=${setMarked}
                 onFile=${(path) => { setFile(path); setFocus(null); setHoverLine(null); }} />
      <${Splitter} onDrag=${dragRight} onReset=${() => setSizes({ ...sizes, left: null, right: null })} />
      <section class="right">
        <div class="circuit-head">
          <${Select} id="circuit-select" label="Circuit" value=${cursor?.program}
                     options=${programs.map((p) => ({ value: p.id, label: circuitLabels.get(p.id) }))}
                     placeholder=${programs.length ? "Choose a circuit" : "No circuits recorded"}
                     onChange=${(id) => moveTo(id, programs.find((p) => p.id === id).ops)} />
          <${FoldAllButton} allFolded=${allFolded} disabled=${!groupCount} onClick=${toggleAllGroups} />
          <button class="small compare-circuits" disabled=${programs.length < 2 || !cursor}
                  title="Compare two circuits in this run" aria-label="Compare circuits"
                  onClick=${() => setComparing({ choose: true })}>Compare</button>
          <${CopyButton} title="Copy the circuit up to the cursor as an image (Qiskit's drawing)" disabled=${!cursor}
                         onCopy=${() => copied(api.copy("circuit", cursor.program, cursor.upto))} />
          <button class="small enlarge" disabled=${!view || view.error} title="Show the circuit over the whole window (Esc closes)"
                  onClick=${() => setFull(true)}>Enlarge</button>
        </div>
        <div class=${`circuit-box ${sizes.circuit ? "sized" : ""}`}
             style=${sizes.circuit ? { height: `${sizes.circuit}px` } : {}}>
        ${view && !view.error && !full && html`
          <${Circuit} view=${view} name=${circuitName} showFile=${showFile} upto=${cursor.upto} gateFindings=${gateFindings} hoverLine=${hoverLine}
                      collapsed=${toggles}
                      onHover=${setHoveredGate}
                      onPick=${(upto) => moveTo(cursor.program, upto)}
                      onToggle=${(group) => toggleGroup(cursor.program, group)} />`}
        </div>
        <${Splitter} rows onDrag=${(x, y) => dragCircuit(y)} onReset=${() => setSizes({ ...sizes, circuit: null })} />
        ${cursor && html`
          <${StatePane} program=${cursor.program} upto=${cursor.upto} state=${state}
                        api=${api} dark=${dark} labels=${qubitsByProgram.get(cursor.program)}
                        onCopy=${() => copied(api.copy("state", cursor.program, cursor.upto))} />`}
      </section>
    </main>
    ${full && view && !view.error && html`
      <div class="overlay">
        <div class="overlay-head">
          <strong>${circuitName}</strong>
          <span class="spacer" />
          <${FoldAllButton} allFolded=${allFolded} disabled=${!groupCount} onClick=${toggleAllGroups} />
          <button class="small" onClick=${() => setFull(false)}>Close (Esc)</button>
        </div>
        <${Circuit} view=${view} name=${circuitName} showFile=${showFile} upto=${cursor.upto} gateFindings=${gateFindings} hoverLine=${hoverLine}
                    collapsed=${toggles}
                    onPick=${(upto) => moveTo(cursor.program, upto)}
                    onToggle=${(group) => toggleGroup(cursor.program, group)} />
      </div>`}
    ${comparing?.choose ? html`<${CircuitComparePicker}
          options=${programs.map((p) => ({ value: p.id, label: circuitLabels.get(p.id) }))}
          program=${cursor.program} onPick=${setComparing} onClose=${() => setComparing(null)} />`
        : comparing && html`<${CompareView} api=${api}
            findingId=${typeof comparing === "string" ? comparing : undefined}
            circuits=${Array.isArray(comparing) ? comparing : undefined}
            severity=${finding?.severity} onClose=${() => setComparing(null)} />`}`;
}

whenReady().then(async (api) => {
  const preference = await api.color_mode().catch(() => ({ mode: "system", revision: 0 }));
  render(html`<${App} api=${api} preference=${preference} />`, document.getElementById("app"));
});
