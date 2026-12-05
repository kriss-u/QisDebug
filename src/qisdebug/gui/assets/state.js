// The state pane: the state after the cursor, as probability bars, an
// amplitude table, Bloch spheres and Qiskit's own drawing. Basis labels put
// qubit 0 on the right, and the pane says so.
import { h } from "preact";
import { useEffect, useState } from "preact/hooks";
import htm from "htm";
import { CopyButton } from "./copy.js";
import { ket, piMultiple, Qubit, qubitName } from "./format.js";

const html = htm.bind(h);

const TABS = [
  ["bars", "Probabilities"],
  ["table", "Amplitudes"],
  ["bloch", "Bloch"],
  ["drawing", "Qiskit drawing"],
];
function phaseText(phase) {
  const exact = piMultiple(phase);
  if (exact !== null) return exact;
  const coefficient = Number((phase / Math.PI).toFixed(3));
  return piMultiple(coefficient * Math.PI) ?? `${coefficient}π`;
}

function phaseColour(phase) {
  return `hsl(${((phase / Math.PI) * 180 + 360) % 360} 70% 50%)`;
}

function BasisOrder({ count, labels }) {
  const indices = count > 6 ? [count - 1, "…", 0] : Array.from({ length: count }, (_, i) => count - 1 - i);
  return html`<div class="bar-axis">Basis order <span class="basis-order">|
    ${indices.map((index) => index === "…" ? index : html`<${Qubit} index=${index} labels=${labels} />`)} ⟩
  </span></div>`;
}

export function Bars({ state, labels, showBasis = true }) {
  return html`
    ${showBasis && html`<${BasisOrder} count=${state.num_qubits} labels=${labels} />`}
    <div class="bars">
      ${state.top.map((a) => html`
        <div class="bar-row">
          <code class="basis">${ket(a.basis)}</code>
          <div class="bar-track"><div class="bar" style=${`width:${(a.probability * 100).toFixed(2)}%`} /></div>
          <span class="num">${a.probability.toFixed(4)}</span>
        </div>`)}
    </div>
    <h4>P(1) per qubit</h4>
    <div class="marginals">
      ${state.p1.map((p, q) => html`
        <div class="marginal" title=${`P(${qubitName(q, labels)} = 1) = ${p.toFixed(4)}`}>
          <div class="marginal-track"><div class="marginal-fill" style=${`height:${(p * 100).toFixed(1)}%`} /></div>
          <${Qubit} index=${q} labels=${labels} />
        </div>`)}
    </div>`;
}

function Table({ state, labels, showBasis }) {
  return html`
    ${showBasis && html`<${BasisOrder} count=${state.num_qubits} labels=${labels} />`}
    <table class="amplitudes">
      <thead><tr><th>basis</th><th>|a|</th><th>phase</th><th class="probability-heading" title="Probability">Pr</th></tr></thead>
      <tbody>
        ${state.top.map((a) => html`
          <tr>
            <td><code>${ket(a.basis)}</code></td>
            <td class="num">${a.magnitude.toFixed(4)}</td>
            <td class="num"><span class="swatch" style=${`background:${phaseColour(a.phase)}`} />${phaseText(a.phase)}</td>
            <td class="num">${a.probability.toFixed(4)}</td>
          </tr>`)}
      </tbody>
    </table>`;
}

function Measurements({ results, upto }) {
  return results.map((result) => {
    const recorded = result.shots !== null;
    const title = recorded ? (result.upto_op === upto ? "Recorded outcomes" : "Earlier recorded outcomes")
      : "Expected outcomes";
    return html`<section class="measurement-result">
      <div class="state-section-head">
        <h4>${title}</h4>
        <span class="state-section-meta">${recorded ? `After instruction ${result.upto_op}` : "Ideal simulation"}</span>
      </div>
      ${recorded && html`<p class="muted"><span class="num">${result.shots.toLocaleString()}</span> shots
        ${result.backend && ` on ${result.backend}`}${result.register_name && ` for ${result.register_name}`}</p>`}
      ${result.skipped ? html`<p class="muted">Unavailable: ${result.skipped}</p>` : html`
        <div class=${`bars measurement-histogram ${recorded ? "with-counts" : ""}`} role="table" aria-label=${title}>
          <div class="bar-row measurement-heading" role="row">
            <span role="columnheader">Outcome</span><span aria-hidden="true" />
            ${recorded && html`<span class="num" role="columnheader">Count</span>`}
            <span class="num" role="columnheader">Percent</span>
          </div>
          ${result.outcomes.map((row) => html`<div class="bar-row" role="row">
            <code class="basis" role="cell">${row.bits}</code>
            <div class="bar-track" aria-hidden="true"><div class="bar" style=${`width:${row.probability * 100}%`} /></div>
            ${recorded && html`<span class="num" role="cell">${row.count.toLocaleString()}</span>`}
            <span class="num" role="cell">${(row.probability * 100).toFixed(2)}%</span>
          </div>`)}
        </div>
        ${result.omitted > 0 && html`<p class="muted">${result.omitted.toLocaleString()} more outcomes</p>`}
      `}
    </section>`;
  });
}

function Picture({ api, tab, program, upto, dark, outcome }) {
  const [image, setImage] = useState(null);
  useEffect(() => {
    let live = true;
    setImage(null);
    const reply = outcome === undefined ? api[tab](program, upto, dark) : api[tab](program, upto, dark, outcome);
    reply.then((found) => live && setImage(found));
    return () => { live = false; };
  }, [api, tab, program, upto, dark, outcome]);
  if (image === null) return html`<p class="muted">Drawing…</p>`;
  if (image.error || image.skipped) return html`<p class="muted">Not drawn: ${image.error || image.skipped}</p>`;
  return html`
    ${image.first_op > 0 && html`<p class="muted">Instructions ${image.first_op + 1}–${image.upto_op} of the circuit so far (the ${image.upto_op - image.first_op} before the cursor).</p>`}
    <img class="picture" src=${`data:image/png;base64,${image.png_b64}`}
         alt=${tab === "bloch" ? "Bloch spheres" : "Circuit drawing"} />`;
}

function StateDetail({ state, labels, tab, api, program, upto, dark, outcome }) {
  const showBasis = outcome === undefined;
  if (tab === "bars") return html`<${Bars} state=${state} labels=${labels} showBasis=${showBasis} />`;
  if (tab === "table") return html`<${Table} state=${state} labels=${labels} showBasis=${showBasis} />`;
  return html`<${Picture} key=${JSON.stringify([tab, dark, program, upto, outcome])}
                         api=${api} tab=${tab} program=${program} upto=${upto} dark=${dark} outcome=${outcome} />`;
}

export function RemainingState({ state, labels, ...detail }) {
  const { remaining } = state;
  const wires = remaining?.qubits.map((q) => labels?.[q] ?? { name: "q", index: q });
  return html`
    <section class="conditional-state">
      ${!remaining ? html`<p class="muted">All qubits have been measured</p>`
        : remaining.skipped ? html`<p class="muted">Conditional state unavailable: ${remaining.skipped}</p>`
        : html`
          <div class="state-section-head">
            <h4>Remaining qubits</h4>
            <span class="state-section-meta">Ideal simulation</span>
          </div>
          ${detail.tab !== "bloch" && html`<${BasisOrder} count=${wires.length} labels=${wires} />`}
          ${remaining.branches.map((branch) => html`
            <section class="conditional-outcome" key=${branch.bits}>
              <h5><span>Outcome <code>${branch.bits}</code></span>
                <span class="num muted">${(branch.probability * 100).toFixed(2)}%</span></h5>
              <div class="conditional-detail">
                <${StateDetail} ...${detail} state=${branch} labels=${wires} outcome=${branch.bits} />
              </div>
            </section>`)}
          ${remaining.omitted > 0 && html`<p class="muted">${remaining.omitted.toLocaleString()} more ideal branches</p>`}
        `}
    </section>`;
}

function MeasuredState({ state, labels, ...detail }) {
  return html`
    <${Measurements} results=${state.measurements} upto=${detail.upto} />
    <${RemainingState} ...${detail} state=${state} labels=${labels} />`;
}

export function StatePane({ api, program, upto, state: received, labels, dark, onCopy }) {
  const [tab, setTab] = useState("bars");
  const state = received?.error || (received?.program === program && received?.upto_op === upto)
    ? received : null;
  const measured = Boolean(state?.measurements?.length);
  const detail = { state, labels, api, tab, program, upto, dark };
  let body;
  if (state === null) body = html`<p class="muted">Computing the state…</p>`;
  else if (state.error) body = html`<p class="muted">${state.error}</p>`;
  else if (measured && tab !== "drawing") body = html`<${MeasuredState} ...${detail} />`;
  else if (state.skipped && tab !== "drawing") body = html`<p class="muted">State not computed: ${state.skipped}</p>`;
  else body = html`<${StateDetail} ...${detail} />`;
  return html`
    <section class="state">
      <div class="tabs">
        ${TABS.map(([key, label]) => html`
          <button class=${tab === key ? "active" : ""} aria-pressed=${tab === key}
                  onClick=${() => setTab(key)}>${label}</button>`)}
        <span class="spacer" />
        <${CopyButton} title=${measured ? "Copy measurements and state" : "Copy the state as text"}
                       disabled=${!state || state.error} onCopy=${onCopy} />
      </div>
      <div class="state-body">
        <p class="muted">After ${upto} instruction${upto === 1 ? "" : "s"}${state && state.top && state.top.length ? `, top ${state.top.length} basis states` : ""}</p>
        ${body}
      </div>
    </section>`;
}
