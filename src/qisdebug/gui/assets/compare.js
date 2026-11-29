// The comparison overlay for a finding that compares two circuits: E2's
// baseline next to this run, or P5's circuit as built next to the transpiled
// one. Each side shows its circuit, its exact outcomes and the state at its
// cursor. For E2 the cursors move together (the gates are aligned); for P5
// ← → move the transpiled side and a click on a gate moves that side only.
import { h } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import htm from "htm";
import { Circuit } from "./circuit.js";
import { Bars } from "./state.js";

const html = htm.bind(h);
const NONE = new Set();

function Outcomes({ side }) {
  if (side.outcomes_skipped) return html`<p class="muted">Outcomes: ${side.outcomes_skipped}</p>`;
  return html`
    <div class="bars">
      ${side.outcomes.map(([key, p]) => html`
        <div class="bar-row">
          <code class="basis">${key}</code>
          <div class="bar-track"><div class="bar" style=${`width:${(p * 100).toFixed(2)}%`} /></div>
          <span class="num">${p.toFixed(4)}</span>
        </div>`)}
    </div>`;
}

function Column({ side, upto, state, onPick }) {
  const target = side.target ? { start: side.target[0], end: side.target[1] } : null;
  return html`
    <section class="compare-side">
      <h3>${side.title} <span class="muted">· ${side.program.program.name || side.program.program.id} · after ${upto} of ${side.length}</span></h3>
      <div class="compare-circuit">
        <${Circuit} view=${side.program} upto=${upto} target=${target} collapsed=${NONE}
                    onPick=${onPick} onToggle=${() => {}} />
      </div>
      <h4>Outcomes</h4>
      <${Outcomes} side=${side} />
      <h4>State at the cursor</h4>
      ${!state ? html`<p class="muted">Computing…</p>`
        : state.skipped ? html`<p class="muted">${state.skipped}</p>`
        : html`<${Bars} state=${state} />`}
    </section>`;
}

function agreement(pair) {
  if (!pair) return "";
  if (pair.fidelity === null) return pair.note || "";
  if (pair.fidelity > 1 - 1e-6) return "The states at the two cursors agree.";
  return `The states at the two cursors differ: fidelity ${pair.fidelity.toFixed(4)}.`;
}

export function CompareView({ api, findingId, onClose }) {
  const [compared, setCompared] = useState(null);
  const [error, setError] = useState(null);
  const [uptos, setUptos] = useState(null);
  const [pair, setPair] = useState(null);
  const asked = useRef(0);

  useEffect(() => {
    api.comparison(findingId).then((found) => {
      if (found.error) { setError(found.error); return; }
      setCompared(found);
      setUptos(found.start);
    });
  }, [findingId]);

  useEffect(() => {
    if (!uptos) return;
    const ticket = ++asked.current;
    setPair(null);
    api.compared_state(uptos[0], uptos[1]).then((found) => {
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
        Home: 0,
        End: compared.after.length,
      };
      if (!(event.key in moves)) return;
      event.preventDefault();
      event.stopPropagation();
      moveAfter(moves[event.key]);
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [compared, uptos]);

  const together = compared && compared.aligned;
  return html`
    <div class="overlay compare">
      <div class="overlay-head">
        <strong>${compared ? `${compared.rule}: ${compared.before.title} and ${compared.after.title}` : "Comparing…"}</strong>
        ${compared && compared.distance !== null && html`
          <span class="muted">outcomes differ by ${compared.distance.toFixed(3)} (total variation)</span>`}
        <span class="spacer" />
        <span class="muted">${together ? "← → step both sides together" : "← → step the transpiled side · click a gate to move that side"} · Home End</span>
        <button class="small" onClick=${onClose}>Close (Esc)</button>
      </div>
      ${error && html`<p class="banner warn">${error}</p>`}
      ${compared && uptos && html`
        <p class="compare-agreement">${agreement(pair)}</p>
        <div class="compare-body">
          <${Column} side=${compared.before} upto=${uptos[0]} state=${pair && pair.before}
                     onPick=${together ? () => {} : moveBefore} />
          <${Column} side=${compared.after} upto=${uptos[1]} state=${pair && pair.after}
                     onPick=${moveAfter} />
        </div>`}
    </div>`;
}
