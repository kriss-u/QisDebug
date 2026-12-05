// Source locations and quantum notation shared by the GUI's views.
import { h } from "preact";
import htm from "htm";

const html = htm.bind(h);
const numeric = new Intl.Collator("en", { numeric: true });

export function compareRules(left, right) {
  return numeric.compare(left, right);
}
export const basename = (path) => path.split(/[\\/]/).pop();
export const ket = (basis) => `|${basis}⟩`;
export const sourceKey = (at) => at ? `${at.file}:${at.line}` : "";

export function registerBits(count, registers) {
  const bits = Array(count).fill(null);
  for (const register of registers || []) {
    if (!register.name) continue;
    register.bits.forEach((bit, index) => {
      if (bits[bit] === null) bits[bit] = { register, index };
    });
  }
  return bits;
}

export function qubitLabels({ num_qubits, qregs }) {
  return registerBits(num_qubits, qregs).map((bit) => bit && {
    name: bit.register.name, index: bit.index,
  });
}

export function qubitName(index, labels) {
  const label = labels?.[index];
  return label ? `${label.name}_${label.index}` : `q${index}`;
}

export function piMultiple(radians) {
  if (radians === 0) return "0";
  const ratio = radians / Math.PI;
  for (const denominator of [1, 2, 3, 4, 6, 8]) {
    const scaled = ratio * denominator;
    const numerator = Math.round(scaled);
    if (numerator !== 0 && Math.abs(scaled - numerator) < 1e-9) {
      const term = numerator === 1 ? "π" : numerator === -1 ? "-π" : `${numerator}π`;
      return denominator === 1 ? term : `${term}/${denominator}`;
    }
  }
  return null;
}

export function sourceLocation(at) {
  const match = /^(.*):(\d+)$/.exec(at || "");
  return match ? { file: match[1], line: Number(match[2]) } : null;
}

export function Location({ at, showFile = false }) {
  const where = typeof at === "string" ? sourceLocation(at) : at;
  if (!where) return null;
  const label = showFile && where.file
    ? `${basename(where.file)}, line ${where.line}` : `Line ${where.line}`;
  return html`<span class="line-reference" title=${where.file ? sourceKey(where) : undefined}>${label}</span>`;
}

export function SourceLink({ at, showFile = false, onGo, inline = false }) {
  const where = typeof at === "string" ? sourceLocation(at) : at;
  if (!where?.file) return html`<${Location} at=${where} showFile=${showFile} />`;
  const label = `Go to line ${where.line}${showFile ? ` in ${basename(where.file)}` : ""}`;
  const go = (event) => {
    event.preventDefault();
    onGo(sourceKey(where));
  };
  if (inline) {
    return html`<a class="inline-source-link" href=${`#source-line-${where.line}`}
                  title=${label} aria-label=${label} onClick=${go}>
      <${Location} at=${where} showFile=${showFile} />
    </a>`;
  }
  return html`<button class="location-action" type="button" title=${sourceKey(where)} onClick=${go}>${label}</button>`;
}

export function Qubit({ index, labels }) {
  const label = labels?.[index];
  return html`<span class="qubit-reference" aria-label=${`Qubit ${qubitName(index, labels)}`}>
    ${label?.name ?? "q"}<sub>${label?.index ?? index}</sub>
  </span>`;
}

const TOKENS = /(`[^`]+`)|(\|[01+−\-…]+[>⟩〉〉])|([<⟨〈〈][01+−\-…]+\|)|(\b[Qq]ubits?\s+(\d+(?:(?:,\s*(?:and\s+)?|\s+and\s+)\d+)*))|((?:[^\s`<>"'(),;]+\.py:|\b[Ll]ine\s+)\d+)|(\b(?:(?:Ancilla|Classical|Quantum)Register|QuantumCircuit|DensityMatrix|(?:Aer|Basic|Statevector)Simulator|Statevector(?:Estimator|Sampler)|(?:Backend)?(?:Estimator|Sampler)V\d+)\b(?:\.[A-Za-z_]\w*)*|\b[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*\(\))/g;

export function formatted(text, showFile = false, context) {
  if (!text) return text;
  const parts = [];
  let end = 0;
  for (const match of text.matchAll(TOKENS)) {
    const [part, code, ketText, bra, qubits, indices, line, identifier] = match;
    parts.push(text.slice(end, match.index));
    if (code || identifier) {
      const content = identifier || code.slice(1, -1);
      parts.push(html`<code class="inline">${content.replace(/\|([01+−\-…]+)[>〉〉]/g, "|$1⟩")}</code>`);
    } else if (ketText || bra) {
      parts.push(html`<span class="state-reference">${ketText ? ket(ketText.slice(1, -1)) : `⟨${bra.slice(1)}`}</span>`);
    } else if (qubits) {
      parts.push(indices.split(/(\d+)/).map((item) => /^\d+$/.test(item)
        ? html`<${Qubit} index=${item} labels=${context?.qubits} />` : item));
    } else if (line) {
      const at = sourceLocation(line) || { line: Number(line.match(/\d+$/)[0]) };
      const where = { ...at, file: at.file || context?.file };
      parts.push(context?.onGo && where.file
        ? html`<${SourceLink} at=${where} showFile=${showFile} onGo=${context.onGo} inline />`
        : html`<${Location} at=${at} showFile=${showFile} />`);
    }
    end = match.index + part.length;
  }
  parts.push(text.slice(end));
  return parts;
}
