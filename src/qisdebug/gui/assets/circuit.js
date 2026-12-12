// The circuit pane: an SVG drawing of one circuit from program(), laid out
// group by group so a function's gates can collapse into one box. Only the
// columns in view are drawn, so circuits with thousands of gates stay fast.
import { h } from "preact";
import { useEffect, useRef, useState } from "preact/hooks";
import htm from "htm";
import { basename, piMultiple, qubitLabels, registerBits, sourceLocation } from "./format.js";

const html = htm.bind(h);

const COL = 52;
const ROW = 46;
const LEFT = 56;
const BAR = 24;
const BOX = 34;
const OVERSCAN = 8;
const CLASSICAL_GAP = 4;

const TARGET = {
  cx: "x", ccx: "x", c3x: "x", c4x: "x", mcx: "x", rccx: "x",
  cy: "y", cz: "z", ccz: "z", ch: "h", cp: "p", mcp: "p",
  crx: "rx", cry: "ry", crz: "rz", cu: "u", cu1: "u1", cu3: "u3",
  csx: "sx", c3sx: "sx", cs: "s", csdg: "sdg", cswap: "swap",
};
const CONTROLS = { ccx: 2, ccz: 2, rccx: 2, c3x: 3, c3sx: 3, c4x: 4, cswap: 1 };

function controlCount(op) {
  if (!(op.name in TARGET)) return 0;
  if (op.name === "mcx" || op.name === "mcp") return op.qubits.length - 1;
  return CONTROLS[op.name] ?? 1;
}

export function circuitWires({ program, ops }) {
  const { num_clbits, cregs } = program;
  const labels = qubitLabels(program).map((label, index) => ({
    kind: "q", ...(label ?? { name: "q", index }),
  }));

  // As in Qiskit, operations other than measurements that use classical bits
  // need individual wires. Loose bits also keep their own wire.
  const bundle = !ops.some((op) => op.name !== "measure" && op.clbits.length);
  const buses = new Map();
  const destinations = registerBits(num_clbits, cregs).map((bit, flat) => {
    const register = bit?.register;
    const name = register?.name || "c";
    const index = bit?.index ?? flat;
    if (bundle && register) {
      if (!buses.has(register)) {
        buses.set(register, labels.length);
        labels.push({ kind: "c", name, size: register.bits.length });
      }
      return { row: buses.get(register), name, index, bundled: true };
    }
    const row = labels.length;
    labels.push({ kind: "c", name, index });
    return { row, name, index, bundled: false };
  });
  return { labels, destinations };
}

function operationRows(op, wires) {
  return [
    ...op.qubits,
    ...op.clbits.flatMap((bit) => wires.destinations[bit] ? [wires.destinations[bit].row] : []),
  ];
}

function rowsOf(op, wires) {
  const rows = operationRows(op, wires);
  return rows.length ? [Math.min(...rows), Math.max(...rows)] : [0, 0];
}

function number(p) {
  return piMultiple(p) ?? p.toFixed(2);
}

// A parameter as drawn: a number as a multiple of π where it is one, a named
// parameter with the value(s) the run bound it to (zeta=π/2, or a few values
// separated by |, or how many there were).
function paramText(p, bindings) {
  if (typeof p !== "string") return number(p);
  const bound = bindings[p];
  if (!bound || bound.length === 0) return p;
  if (bound.length > 3) return `${p} (${bound.length} values)`;
  return `${p}=${bound.map(number).join("|")}`;
}
const paramsOf = (op, bindings) => op.params.map((p) => paramText(p, bindings)).join(",");

const PARAM_CHAR = 6.1;
const LABEL_CHAR = 7.3;

// Each column is as wide as its widest gate needs, never narrower than COL,
// so a parameter with its bound value is never cut off. Returns where each
// column starts and how wide it is.
export function columnGeometry(placed, bindings, left = LEFT) {
  const widths = new Array(placed.columns).fill(COL);
  for (const item of placed.items) {
    if (item.kind !== "op") continue;
    const text = paramsOf(item.op, bindings);
    const need = Math.max(text.length * PARAM_CHAR, Math.min(item.op.name.length, 5) * LABEL_CHAR) + 20;
    widths[item.col] = Math.max(widths[item.col], Math.ceil(need));
  }
  const starts = [];
  let at = left;
  for (const w of widths) { starts.push(at); at += w; }
  return { widths, starts, end: at };
}

// Each op goes in the first column free on every row it spans; groups are
// fenced so that one function's gates never interleave with the next one's.
export function layout(view, collapsed, wires = circuitWires(view)) {
  const free = new Array(Math.max(1, wires.labels.length)).fill(0);
  const position = new Map(view.ops.map((op, i) => [op.index, i]));
  const items = [];
  const spans = [];
  let floor = 0;
  view.groups.forEach((group, gi) => {
    const first = position.get(group.op_start) ?? 0;
    const last = position.get(group.op_end) ?? first;
    const ops = view.ops.slice(first, last + 1);
    if (collapsed.has(gi)) {
      let lo = Infinity;
      let hi = -Infinity;
      for (const op of ops) {
        const [a, b] = rowsOf(op, wires);
        lo = Math.min(lo, a);
        hi = Math.max(hi, b);
      }
      items.push({ kind: "group", group, gi, col: floor, lo, hi });
      free.fill(floor + 1);
      spans.push({ group, gi, start: floor, end: floor });
      floor += 1;
      return;
    }
    let end = floor;
    for (const op of ops) {
      const [lo, hi] = rowsOf(op, wires);
      let col = floor;
      for (let r = lo; r <= hi; r++) col = Math.max(col, free[r]);
      for (let r = lo; r <= hi; r++) free[r] = col + 1;
      items.push({ kind: "op", op, col, lo, hi });
      end = Math.max(end, col);
    }
    spans.push({ group, gi, start: floor, end });
    floor = Math.max(floor, ...free);
  });
  return { items, spans, columns: Math.max(floor, 1) };
}

const CHAR = 6.2;

function fit(text, width) {
  const room = Math.floor(width / CHAR);
  if (text.length <= room) return text;
  return room <= 1 ? "" : text.slice(0, room - 1) + "…";
}

function opClass(op, props) {
  const classes = ["op"];
  if (op.index >= props.upto) classes.push("future");
  if (op.index === props.upto - 1) classes.push("current");
  const targets = props.gateFindings ?? (props.target ? [props.target] : []);
  const match = targets.find(({ start, end }) => op.index >= start && op.index <= end);
  if (match) {
    classes.push("target", match.severity === "warning" ? "target-warning" : "target-problem");
  }
  if (props.hoverLine && op.at === props.hoverLine) classes.push("hover");
  return classes.join(" ");
}

// A gate's box is a BOX-sided square, wider only when its label or
// parameters need it, so every one-qubit gate (a measurement too) is the
// same square whatever else shares its column.
function box(cx, y1, y2, label, params) {
  const top = y1 - BOX / 2;
  const height = y2 - y1 + BOX;
  const text = Math.max(label.length * LABEL_CHAR, params.length * PARAM_CHAR) + 12;
  const boxWidth = Math.max(BOX, Math.ceil(text));
  return html`
    <rect class="gate" x=${cx - boxWidth / 2} y=${top} width=${boxWidth} height=${height} />
    <text class="gate-label" x=${cx} y=${(y1 + y2) / 2 + (params ? -2 : 4)}>${label}</text>
    ${params && html`<text class="gate-param" x=${cx} y=${(y1 + y2) / 2 + 11}>${params}</text>`}`;
}

function drawOp(op, cx, y, bindings, wires) {
  const params = op.params.length ? paramsOf(op, bindings) : "";
  const label = op.name.length > 5 ? op.name.slice(0, 4) + "…" : op.name;
  if (op.name === "barrier") {
    const ys = op.qubits.map((q) => y(q));
    return html`<line class="barrier" x1=${cx} x2=${cx}
      y1=${Math.min(...ys) - ROW / 2 + 4} y2=${Math.max(...ys) + ROW / 2 - 4} />`;
  }
  if (op.name === "measure") {
    const yq = y(op.qubits[0]);
    const gate = box(cx, yq, yq, "M", "");
    const destination = wires.destinations[op.clbits[0]];
    if (!destination) return gate;
    const yc = y(destination.row);
    return html`
      ${[-1.5, 1.5].map((offset) => html`<line class="measure-line" x1=${cx + offset} x2=${cx + offset}
                                               y1=${yq} y2=${yc - 6} />`)}
      <path class="measure-arrow" d=${`M${cx - 5} ${yc - 8} H${cx + 5} L${cx} ${yc + 1} Z`} />
      ${destination.bundled && html`<text class="measure-index" x=${cx + 6} y=${yc + 14}>${destination.index}</text>`}
      ${gate}`;
  }
  const controls = controlCount(op);
  const ys = operationRows(op, wires).map(y);
  if (!ys.length) return null;
  const lo = Math.min(...ys);
  const hi = Math.max(...ys);
  const target = TARGET[op.name] ?? op.name;
  const stem = op.qubits.length > 1 && (controls > 0 || target === "swap")
    ? html`<line class="wire-link" x1=${cx} x2=${cx} y1=${lo} y2=${hi} />`
    : null;
  const dots = ys.slice(0, controls).map((cy) => html`<circle class="control" cx=${cx} cy=${cy} r="5" />`);
  const targets = ys.slice(controls);
  let head;
  if (target === "swap") {
    head = targets.map((cy) => html`<path class="swap" d=${`M${cx - 7} ${cy - 7} L${cx + 7} ${cy + 7} M${cx + 7} ${cy - 7} L${cx - 7} ${cy + 7}`} />`);
  } else if (controls > 0 && target === "x") {
    const cy = targets[0];
    head = html`<circle class="plus" cx=${cx} cy=${cy} r="12" />
      <path class="plus-cross" d=${`M${cx - 12} ${cy} L${cx + 12} ${cy} M${cx} ${cy - 12} L${cx} ${cy + 12}`} />`;
  } else if (controls > 0 && target === "z") {
    head = html`<circle class="control" cx=${cx} cy=${targets[0]} r="5" />`;
  } else if (controls > 0) {
    head = box(cx, Math.min(...targets), Math.max(...targets), target, params);
  } else {
    head = box(cx, lo, hi, op.name === "reset" ? "|0⟩" : label, params);
  }
  return html`${stem}${dots}${head}`;
}

export function Circuit(props) {
  const { view, name, showFile, collapsed, onPick, onToggle, onHover } = props;
  const scroller = useRef(null);
  const [viewport, setViewport] = useState([0, 60]);
  const wires = circuitWires(view);
  const placed = layout(view, collapsed, wires);
  const nq = view.program.num_qubits;
  const showBar = view.groups.length > 1;
  const top = showBar ? BAR : 6;
  const y = (row) => top + row * ROW + ROW / 2;
  const labelText = wires.labels.map(({ name }) => fit(name, CHAR * 22));
  const left = Math.max(LEFT, ...wires.labels.map(({ index, size }, row) =>
    Math.ceil(25 + LABEL_CHAR * (labelText[row].length + String(index ?? size).length + Number(Boolean(size))))));
  const bindings = view.bindings || {};
  const geo = columnGeometry(placed, bindings, left);
  const x = (col) => geo.starts[col] + geo.widths[col] / 2;
  const spanX = (start, end) => [geo.starts[start], geo.starts[end] + geo.widths[end] - geo.starts[start]];
  // The first column whose right edge is past ``px``, for drawing only what is in view.
  const columnAt = (px) => {
    let lo = 0;
    let hi = geo.starts.length - 1;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (geo.starts[mid] + geo.widths[mid] <= px) lo = mid + 1; else hi = mid;
    }
    return lo;
  };
  const width = geo.end + COL;
  const height = top + wires.labels.length * ROW + 8;

  // The labels live outside the scrolling drawing so they stay on the left
  // when it scrolls sideways; they follow its vertical scroll.
  const [scrollTop, setScrollTop] = useState(0);
  const measure = () => {
    const el = scroller.current;
    if (!el) return;
    setScrollTop(el.scrollTop);
    const first = columnAt(el.scrollLeft) - OVERSCAN;
    const last = columnAt(el.scrollLeft + el.clientWidth) + OVERSCAN;
    setViewport([first, last]);
  };
  useEffect(measure, [view, collapsed]);

  const active = props.upto - 1;
  const current = placed.items.find((item) => item.kind === "op"
    ? item.op.index === active
    : item.group.op_start <= active && active <= item.group.op_end);
  const cursorX = current ? geo.starts[current.col] + geo.widths[current.col] : left;
  const follow = () => {
    const el = scroller.current;
    if (!el || !el.clientWidth) return;
    // Before the first instruction there is no gate to follow: go to the start.
    if (!current) { if (props.upto === 0) el.scrollLeft = 0; return; }
    const cx = x(current.col);
    if (cx < el.scrollLeft + left || cx > el.scrollLeft + el.clientWidth - COL) {
      el.scrollLeft = Math.max(0, cx - el.clientWidth / 2);
    }
  };
  useEffect(follow, [props.upto, view, cursorX]);
  const onResize = useRef(null);
  onResize.current = () => { follow(); measure(); };
  // A hidden drawing (the narrow layout shows one pane at a time) has no
  // width, so what is in view is worked out again once it is shown or resized.
  useEffect(() => {
    const el = scroller.current;
    if (!el) return undefined;
    const observer = new ResizeObserver(() => onResize.current());
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  const [first, last] = viewport;
  const visible = placed.items.filter((item) => item.col >= first && item.col <= last);

  const bitName = (wire) => `${wire.name}_${wire.index}`;
  const instructionTitle = (op) => {
    const where = sourceLocation(op.at);
    const location = where
      ? `\n${showFile ? `${basename(where.file)}, line` : "Line"} ${where.line}` : "";
    const label = op.name + (op.params.length ? `(${paramsOf(op, bindings)})` : "");
    const qubits = op.qubits.map((q) => wires.labels[q]).filter(Boolean).map(bitName);
    const clbits = op.clbits.map((c) => wires.destinations[c]).filter(Boolean).map(bitName);
    return `${label}${qubits.length ? ` on ${qubits.join(", ")}` : ""}${clbits.length ? ` into ${clbits.join(", ")}` : ""}${location}`;
  };
  return html`
    <div class="circuit-frame">
    <div class="circuit-scroll" ref=${scroller} onScroll=${measure}>
      <svg class="circuit" width=${width} height=${height} role="img"
           aria-label=${name || view.program.name || view.program.id}>
        ${showBar && placed.spans.filter((s) => s.end >= first && s.start <= last).map((s) => html`
          <g class="group-bar ${collapsed.has(s.gi) ? "collapsed" : ""}" onClick=${() => onToggle(s.gi)}>
            <title>${collapsed.has(s.gi) ? "Expand" : "Collapse"} ${s.group.function}${showFile && s.group.file ? ` (${basename(s.group.file)})` : ""}</title>
            <rect x=${spanX(s.start, s.end)[0] + 2} y="3" width=${spanX(s.start, s.end)[1] - 4} height=${BAR - 8} rx="3" />
            <text x=${spanX(s.start, s.end)[0] + 6} y=${BAR - 9}>${fit(s.group.function.split(".").pop(), spanX(s.start, s.end)[1] - 12)}</text>
          </g>`)}
        ${Array.from({ length: nq }, (_, q) => html`
          <line class="wire" x1=${left - 6} x2=${width} y1=${y(q)} y2=${y(q)} />`)}
        ${wires.labels.slice(nq).map((wire, index) => html`
          <g class=${wire.size ? "classical-wire classical-bus" : "classical-wire"}>
            ${[-CLASSICAL_GAP / 2, CLASSICAL_GAP / 2].map((offset) => {
              const at = y(nq + index) + offset;
              return html`<line class="cwire" x1=${left - 6} x2=${width} y1=${at} y2=${at} />`;
            })}
          </g>`)}
        ${visible.map((item) => item.kind === "group"
          ? html`<g class=${`collapsed-group op ${item.group.op_end >= props.upto ? "future" : ""}`}
                    onClick=${() => onPick(item.group.op_end + 1)}>
              <title>${item.group.function}</title>
              <rect x=${geo.starts[item.col] + 3} y=${y(item.lo) - BOX / 2} width=${geo.widths[item.col] - 6}
                    height=${(item.hi - item.lo) * ROW + BOX} />
              <text class="gate-label" x=${x(item.col)} y=${(y(item.lo) + y(item.hi)) / 2 + 4}>
                ${item.group.function.split(".").pop().slice(0, 5)}
              </text>
            </g>`
          : html`<g class=${opClass(item.op, props)} onClick=${() => onPick(item.op.index + 1)}
                    onMouseEnter=${onHover ? () => onHover(item.op.at) : undefined}
                    onMouseLeave=${onHover ? () => onHover(null) : undefined}>
              <title>${instructionTitle(item.op)}</title>
              ${drawOp(item.op, x(item.col), y, bindings, wires)}
            </g>`)}
        <line class="cursor-line" x1=${cursorX} x2=${cursorX} y1=${top - 2} y2=${height - 4} />
      </svg>
    </div>
    <svg class="circuit-labels" width=${left - 8} height=${height} aria-hidden="true"
         style=${{ transform: `translateY(${-scrollTop}px)` }}>
      ${wires.labels.map((wire, row) => html`
        <text class=${`wire-label wire-label-${wire.kind}`} x="8" y=${y(row) + 3}>
          <title>${wire.size ? `${wire.name} (${wire.size} bits)` : bitName(wire)}</title>
          ${labelText[row]}${wire.index !== undefined && html`<tspan dy="3" font-size="9">${wire.index}</tspan>`}
        </text>
        ${wire.size && html`<text class="wire-size" x=${left - 12} y=${y(row) + 3}>${wire.size}/</text>`}`)}
    </svg>
    </div>`;
}
