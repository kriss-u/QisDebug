// The state pane: the state after the cursor, as probability bars, an
// amplitude table, Bloch spheres and Qiskit's own drawing. Basis labels put
// qubit 0 on the right, and the pane says so.
import { h } from "preact";
import { useEffect, useState } from "preact/hooks";
import htm from "htm";
import { CopyButton } from "./copy.js";

const html = htm.bind(h);

const TABS = [
  ["bars", "Probabilities"],
  ["table", "Amplitudes"],
  ["bloch", "Bloch"],
  ["drawing", "Qiskit drawing"],
];

const dark = () => window.matchMedia("(prefers-color-scheme: dark)").matches;

function phaseText(phase) {
  return `${(phase / Math.PI).toFixed(3)}π`;
}

function phaseColour(phase) {
  return `hsl(${((phase / Math.PI) * 180 + 360) % 360} 70% 50%)`;
}

function qubitOrder(n) {
  const labels = Array.from({ length: n }, (_, i) => `q${n - 1 - i}`);
  return n > 6 ? `${labels[0]} … q0` : labels.join(" ");
}

export function Bars({ state }) {
  return html`
    <div class="bar-axis">basis |${qubitOrder(state.num_qubits)}⟩, qubit 0 on the right</div>
    <div class="bars">
      ${state.top.map((a) => html`
        <div class="bar-row">
          <code class="basis">|${a.basis}⟩</code>
          <div class="bar-track"><div class="bar" style=${`width:${(a.probability * 100).toFixed(2)}%`} /></div>
          <span class="num">${a.probability.toFixed(4)}</span>
        </div>`)}
    </div>
    <h4>P(1) per qubit</h4>
    <div class="marginals">
      ${state.p1.map((p, q) => html`
        <div class="marginal" title=${`P(q${q} = 1) = ${p.toFixed(4)}`}>
          <div class="marginal-track"><div class="marginal-fill" style=${`height:${(p * 100).toFixed(1)}%`} /></div>
          <span>q${q}</span>
        </div>`)}
    </div>`;
}

function Table({ state }) {
  return html`
    <table class="amplitudes">
      <thead><tr><th>basis</th><th>|a|</th><th>phase</th><th>p</th></tr></thead>
      <tbody>
        ${state.top.map((a) => html`
          <tr>
            <td><code>|${a.basis}⟩</code></td>
            <td class="num">${a.magnitude.toFixed(4)}</td>
            <td class="num"><span class="swatch" style=${`background:${phaseColour(a.phase)}`} />${phaseText(a.phase)}</td>
            <td class="num">${a.probability.toFixed(4)}</td>
          </tr>`)}
      </tbody>
    </table>`;
}

function Picture({ load, args }) {
  const [image, setImage] = useState(null);
  useEffect(() => {
    let live = true;
    setImage(null);
    load(...args, dark()).then((reply) => live && setImage(reply));
    return () => { live = false; };
  }, args);
  if (image === null) return html`<p class="muted">Drawing…</p>`;
  if (image.error || image.skipped) return html`<p class="muted">Not drawn: ${image.error || image.skipped}</p>`;
  return html`
    ${image.first_op > 0 && html`<p class="muted">Instructions ${image.first_op + 1}–${image.upto_op} of the circuit so far (the ${image.upto_op - image.first_op} before the cursor).</p>`}
    <img class="picture" src=${`data:image/png;base64,${image.png_b64}`} alt="" />`;
}

export function StatePane({ api, program, upto, state, onCopy }) {
  const [tab, setTab] = useState("bars");
  let body;
  if (state === null) body = html`<p class="muted">Computing the state…</p>`;
  else if (state.error) body = html`<p class="muted">${state.error}</p>`;
  else if (state.skipped && tab !== "drawing") body = html`<p class="muted">State not computed: ${state.skipped}</p>`;
  else if (tab === "bars") body = html`<${Bars} state=${state} />`;
  else if (tab === "table") body = html`<${Table} state=${state} />`;
  // Each picture tab gets its own instance (key): with one shared instance,
  // switching between Bloch and the drawing kept the first picture, since the
  // circuit and position it loads for had not changed.
  else if (tab === "bloch") body = html`<${Picture} key="bloch" load=${api.bloch} args=${[program, upto]} />`;
  else body = html`<${Picture} key="drawing" load=${api.drawing} args=${[program, upto]} />`;
  return html`
    <section class="state">
      <div class="tabs">
        ${TABS.map(([key, label]) => html`
          <button class=${tab === key ? "active" : ""} onClick=${() => setTab(key)}>${label}</button>`)}
        <span class="bit-order">qubit 0 is the rightmost bit</span>
        <${CopyButton} title="Copy the state as text" disabled=${!state || state.error} onCopy=${onCopy} />
      </div>
      <div class="state-body">
        <p class="muted">After ${upto} instruction${upto === 1 ? "" : "s"}${state && state.top && state.top.length ? `, top ${state.top.length} basis states` : ""}</p>
        ${body}
      </div>
    </section>`;
}
