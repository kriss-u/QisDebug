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
const MEASUREMENT_TABS = [["measurements", "Measurements"], ...TABS];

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

export function Bars({ state, labels }) {
  return html`
    <${BasisOrder} count=${state.num_qubits} labels=${labels} />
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

function Table({ state, labels }) {
  return html`
    <${BasisOrder} count=${state.num_qubits} labels=${labels} />
    <table class="amplitudes">
      <thead><tr><th>basis</th><th>|a|</th><th>phase</th><th>p</th></tr></thead>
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
    const title = recorded
      ? `${result.upto_op === upto ? "Recorded" : "Earlier recorded"} outcomes after instruction ${result.upto_op}`
      : "Expected outcomes (ideal simulation)";
    return html`<section class="measurement">
      <h4>${title}</h4>
      ${recorded && html`<p class="muted">${result.shots.toLocaleString()} shots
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

function ConditionalPicker({ branch, remaining, labels, onOutcome }) {
  return html`<div class="conditional-state">
    <div class="conditional-wires"><strong>Remaining qubits</strong>
      ${labels.map((_, index) => html`<${Qubit} index=${index} labels=${labels} />`)}
    </div>
    <label class="conditional-picker">Ideal state for outcome
      <select aria-label="Measurement outcome" value=${branch.bits}
              onChange=${(event) => onOutcome(event.currentTarget.value)}>
        ${remaining.branches.map((entry) => html`
          <option value=${entry.bits}>${entry.bits} (${(entry.probability * 100).toFixed(2)}%)</option>`)}
      </select>
    </label>
  </div>`;
}

export function StatePane({ api, program, upto, state: received, labels, dark, onCopy }) {
  const [tab, setTab] = useState("bars");
  const [measurementTab, setMeasurementTab] = useState("measurements");
  const [outcome, setOutcome] = useState(null);
  const state = received?.error || (received?.program === program && received?.upto_op === upto)
    ? received : null;
  const measured = Boolean(state?.measurements?.length);
  const remaining = state?.remaining;
  const branch = remaining?.branches.find((entry) => entry.bits === outcome) ?? remaining?.branches[0];
  const conditionalLabels = branch && remaining.qubits.map((q) => labels?.[q] ?? { name: "q", index: q });
  const active = measured && tab !== "drawing" ? measurementTab : tab;
  const selectTab = (key) => {
    if (measured && key !== "drawing") {
      setMeasurementTab(key);
      if (tab === "drawing") setTab("bars");
    } else setTab(key);
  };
  const displayedState = measured ? branch : state;
  const displayedLabels = measured ? conditionalLabels : labels;
  let body;
  if (state === null) body = html`<p class="muted">Computing the state…</p>`;
  else if (state.error) body = html`<p class="muted">${state.error}</p>`;
  else if (active === "measurements") body = html`<${Measurements} results=${state.measurements} upto=${upto} />`;
  else if (measured && !branch && active !== "drawing") body = html`
    <div class="measurement-empty">
      <p>${remaining?.skipped ? "Conditional state unavailable" : "All qubits have been measured"}</p>
      ${remaining?.skipped && html`<p class="muted">${remaining.skipped}</p>`}
      <button class="small" type="button" onClick=${() => selectTab("measurements")}>View measurements</button>
    </div>`;
  else if (state.skipped && !branch && active !== "drawing") body = html`<p class="muted">State not computed: ${state.skipped}</p>`;
  else if (active === "bars") body = html`<${Bars} state=${displayedState} labels=${displayedLabels} />`;
  else if (active === "table") body = html`<${Table} state=${displayedState} labels=${displayedLabels} />`;
  // Replace the previous picture immediately when switching tabs or palettes.
  else {
    const bits = active === "bloch" ? branch?.bits : undefined;
    body = html`<${Picture} key=${JSON.stringify([active, dark, bits])} api=${api} tab=${active}
                            program=${program} upto=${upto} dark=${dark} outcome=${bits} />`;
  }
  return html`
    <section class="state">
      <div class="tabs">
        ${(measured ? MEASUREMENT_TABS : TABS).map(([key, label]) => html`
          <button class=${active === key ? "active" : ""} aria-pressed=${active === key}
                  onClick=${() => selectTab(key)}>${label}</button>`)}
        <span class="spacer" />
        <${CopyButton} title=${measured ? "Copy measurement outcomes" : "Copy the state as text"}
                       disabled=${!state || state.error} onCopy=${onCopy} />
      </div>
      <div class="state-body">
        <p class="muted">After ${upto} instruction${upto === 1 ? "" : "s"}${state && state.top && state.top.length ? `, top ${state.top.length} basis states` : ""}</p>
        ${branch && active !== "drawing" && active !== "measurements" && html`
          <${ConditionalPicker} branch=${branch} remaining=${remaining}
                                labels=${conditionalLabels} onOutcome=${setOutcome} />`}
        ${body}
      </div>
    </section>`;
}
