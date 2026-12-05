// Source locations and quantum notation shared by the GUI's views.
import { h } from "preact";
import htm from "htm";

const html = htm.bind(h);

export const basename = (path) => path.split(/[\\/]/).pop();
export const qubit = (index) => `q${index}`;
export const ket = (basis) => `|${basis}⟩`;
export const sourceKey = (at) => at ? `${at.file}:${at.line}` : "";

export function circuitLabel(name, index) {
  if (name && !/^circuit-\d+$/.test(name)) return name;
  return index === undefined ? "Circuit" : `Circuit ${index + 1}`;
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

export function Qubit({ index }) {
  return html`<span class="qubit-reference" aria-label=${`Qubit ${index}`}>q<sub>${index}</sub></span>`;
}

const TOKENS = /(`[^`]+`)|(\|[01+−\-…]+[>⟩〉〉])|([<⟨〈〈][01+−\-…]+\|)|(\bqubits?\s+(\d+(?:(?:,\s*(?:and\s+)?|\s+and\s+)\d+)*))|((?:[^\s`<>"'(),;]+\.py:|\bline\s+)\d+)/gi;

export function formatted(text, showFile = false) {
  if (!text) return text;
  const parts = [];
  let end = 0;
  for (const match of text.matchAll(TOKENS)) {
    const [part, code, ketText, bra, qubits, indices, line] = match;
    parts.push(text.slice(end, match.index));
    if (code) {
      const content = code.slice(1, -1);
      parts.push(html`<code class="inline">${content.replace(/\|([01+−\-…]+)[>〉〉]/g, "|$1⟩")}</code>`);
    } else if (ketText || bra) {
      parts.push(html`<span class="state-reference">${ketText ? ket(ketText.slice(1, -1)) : `⟨${bra.slice(1)}`}</span>`);
    } else if (qubits) {
      parts.push(indices.split(/(\d+)/).map((item) => /^\d+$/.test(item)
        ? html`<${Qubit} index=${item} />` : item));
    } else if (line) {
      const at = sourceLocation(line) || { line: Number(line.match(/\d+$/)[0]) };
      parts.push(html`<${Location} at=${at} showFile=${showFile} />`);
    }
    end = match.index + part.length;
  }
  parts.push(text.slice(end));
  return parts;
}
