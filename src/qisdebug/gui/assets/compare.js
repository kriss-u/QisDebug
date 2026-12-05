// The comparison overlay for a finding that compares two circuits: E2's
// baseline next to this run, or P5's circuit as built next to the transpiled
// one. Each side shows its circuit, its exact outcomes and the state at its
// cursor. For E2 the cursors move together (the gates are aligned); for P5
// ← → move the transpiled side and a click on a gate moves that side only.
import { h } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import htm from "htm";
import { Circuit } from "./circuit.js";
import { qubitLabels } from "./format.js";
import { Select } from "./select.js";
import { Bars, RemainingState } from "./state.js";

const html = htm.bind(h);
const NONE = new Set();
let comparisonRevision = 0;

function Outcomes({ side }) {
  if (side.outcomes_skipped) return html`<p class="muted">Outcomes: ${side.outcomes_skipped}</p>`;
  return html`
    <div class="bars comparison-outcomes">
      ${side.outcomes.map(([key, p]) => html`
        <div class="bar-row">
          <code class="basis">${key}</code>
          <div class="bar-track"><div class="bar" style=${`width:${(p * 100).toFixed(2)}%`} /></div>
          <span class="num" title=${side.shots === null ? undefined : `${Math.round(p * side.shots).toLocaleString()} shots`}>
            ${(100 * p).toFixed(2)}%
          </span>
        </div>`)}
    </div>`;
}

function Column({ side, upto, state, severity, onPick, linked }) {
  const target = side.target ? { start: side.target[0], end: side.target[1], severity } : null;
  const labels = qubitLabels(side.program.program);
  return html`
    <section class="compare-side">
      <div class="compare-side-head">
        <div>
          <h3>${side.title}</h3>
          <span class="muted">After ${upto} of ${side.length} instructions</span>
        </div>
        ${linked ? html`<span class="muted">Follows the right circuit</span>` : html`
          <div class="compare-step">
            <button class="small" aria-label=${`Previous instruction in ${side.title}`}
                    disabled=${upto === 0} onClick=${() => onPick(upto - 1)}>←</button>
            <button class="small" aria-label=${`Next instruction in ${side.title}`}
                    disabled=${upto === side.length} onClick=${() => onPick(upto + 1)}>→</button>
          </div>`}
      </div>
      <div class="compare-circuit">
        <${Circuit} view=${side.program} name=${side.title} upto=${upto} target=${target} collapsed=${NONE}
                    onPick=${onPick} onToggle=${() => {}} />
      </div>
      <h4>${side.shots === null ? "Expected outcomes" : "Recorded outcomes"}</h4>
      ${side.shots !== null && html`<span class="muted">
        ${side.shots.toLocaleString()} shots${side.backend ? ` on ${side.backend}` : ""}
        after instruction ${side.outcome_position}
      </span>`}
      <${Outcomes} side=${side} />
      <h4>State at the cursor</h4>
      ${!state ? html`<p class="muted">Computing…</p>`
        : state.measurements?.length ? html`<${RemainingState} state=${state} labels=${labels} tab="bars" />`
        : state.skipped ? html`<p class="muted">${state.skipped}</p>`
        : html`<${Bars} state=${state} labels=${labels} />`}
    </section>`;
}

function agreement(pair) {
  if (!pair) return "";
  if (pair.fidelity === null) return pair.note || "";
  if (pair.fidelity > 1 - 1e-6) return "The states at the two cursors agree.";
  return `The states at the two cursors differ: fidelity ${pair.fidelity.toFixed(4)}.`;
}

export function CircuitComparePicker({ options, program, onPick, onClose }) {
  const [left, setLeft] = useState(program);
  const [right, setRight] = useState(null);
  useEffect(() => {
    const dismiss = (event) => { if (event.key === "Escape") onClose(); };
    window.addEventListener("keydown", dismiss);
    return () => window.removeEventListener("keydown", dismiss);
  }, [onClose]);
  return html`<div class="overlay compare-picker" role="dialog" aria-modal="true" aria-label="Compare circuits">
    <div class="overlay-head">
      <strong>Compare circuits</strong>
      <span class="spacer" />
      <button class="small" onClick=${onClose}>Close</button>
    </div>
    <div class="compare-choices">
      <label for="compare-left">Left circuit</label>
      <${Select} id="compare-left" label="Left circuit" options=${options} value=${left}
                 onChange=${(value) => { setLeft(value); if (value === right) setRight(null); }} />
      <label for="compare-right">Right circuit</label>
      <${Select} id="compare-right" label="Right circuit"
                 options=${options.filter((option) => option.value !== left)} value=${right}
                 placeholder="Choose a circuit" onChange=${setRight} />
      <button disabled=${!left || !right} onClick=${() => onPick([left, right])}>Compare</button>
    </div>
  </div>`;
}

export function CompareView({ api, findingId, circuits, severity, onClose }) {
  const [compared, setCompared] = useState(null);
  const [error, setError] = useState(null);
  const [uptos, setUptos] = useState(null);
  const [pair, setPair] = useState(null);
  const asked = useRef(0);
  const revision = useRef(0);

  useEffect(() => {
    let live = true;
    revision.current = ++comparisonRevision;
    const request = circuits
      ? api.compare_circuits(...circuits, revision.current)
      : api.comparison(findingId, revision.current);
    request.then((found) => {
      if (!live) return;
      if (found.error) { setError(found.error); return; }
      setCompared(found);
      setUptos(found.start);
    }).catch(() => live && setError("Could not open the comparison."));
    return () => { live = false; asked.current += 1; };
  }, [api, findingId, circuits]);

  useEffect(() => {
    if (!uptos) return;
    const ticket = ++asked.current;
    setPair(null);
    api.compared_state(uptos[0], uptos[1], revision.current).then((found) => {
      if (ticket === asked.current) setPair(found.error ? { fidelity: null, note: found.error } : found);
    });
  }, [uptos && uptos[0], uptos && uptos[1]]);

  const clamp = (value, length) => Math.max(0, Math.min(value, length));
  const moveAfter = (upto) => {
    const after = clamp(upto, compared.after.length);
    const before = compared.aligned ? compared.aligned[after] : uptos[0];
    setUptos([before, after]);
  };
  const moveBefore = (upto) => setUptos([clamp(upto, compared.before.length), uptos[1]]);

  useEffect(() => {
    const onKey = (event) => {
      if (event.key === "Escape") { event.preventDefault(); onClose(); return; }
      if (!compared || !uptos) return;
      const moves = {
        ArrowRight: uptos[1] + 1,
        ArrowLeft: uptos[1] - 1,
      };
      if (!(event.key in moves) && !["Home", "End"].includes(event.key)) return;
      event.preventDefault();
      event.stopPropagation();
      if (event.key === "Home") setUptos([0, 0]);
      else if (event.key === "End") setUptos([compared.before.length, compared.after.length]);
      else if (event.shiftKey && !compared.aligned) {
        moveBefore(uptos[0] + (event.key === "ArrowRight" ? 1 : -1));
      } else moveAfter(moves[event.key]);
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [compared, uptos]);

  const together = compared && compared.aligned;
  return html`
    <div class="overlay compare" role="dialog" aria-modal="true" aria-label="Compare circuits">
      <div class="overlay-head">
        <strong>${compared?.rule ? `Compare circuits (${compared.rule})` : "Compare circuits"}</strong>
        ${compared && compared.distance !== null && html`
          <span class="muted" title="Total variation distance between the two outcome distributions">
            Outcome distance ${(100 * compared.distance).toFixed(1)}%
          </span>`}
        <span class="spacer" />
        <button class="small" onClick=${onClose}>Close (Esc)</button>
      </div>
      ${error && html`<p class="banner warn">${error}</p>`}
      ${!compared && !error && html`<p class="compare-agreement" role="status">Loading circuits…</p>`}
      ${compared && uptos && html`
        <p class="compare-agreement">${agreement(pair)}</p>
        <div class="compare-body">
          <${Column} side=${compared.before} upto=${uptos[0]} state=${pair && pair.before} severity=${severity}
                     onPick=${together ? () => {} : moveBefore} linked=${together} />
          <${Column} side=${compared.after} upto=${uptos[1]} state=${pair && pair.after} severity=${severity}
                     onPick=${moveAfter} />
        </div>`}
    </div>`;
}
