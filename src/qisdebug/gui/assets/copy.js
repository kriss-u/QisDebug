// The copy icon each pane puts in its corner. A click runs `onCopy` (which
// returns a promise from the bridge); the icon turns into a check mark for a
// moment so the click is seen where it was made.
import { h } from "preact";
import { useState } from "preact/hooks";
import htm from "htm";

const html = htm.bind(h);
const DONE_MS = 1200;

const COPY = html`<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true">
  <rect x="5.5" y="5.5" width="8" height="8" rx="1.5" fill="none" stroke="currentColor" stroke-width="1.3" />
  <path d="M10.5 3.5v-.5a1.5 1.5 0 0 0-1.5-1.5H4A1.5 1.5 0 0 0 2.5 3v5A1.5 1.5 0 0 0 4 9.5h.5" fill="none" stroke="currentColor" stroke-width="1.3" />
</svg>`;

const CHECK = html`<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true">
  <path d="M3 8.5l3 3 7-7" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" />
</svg>`;

export function CopyButton({ title, onCopy, disabled = false }) {
  const [done, setDone] = useState(false);
  const click = (event) => {
    event.stopPropagation();
    Promise.resolve(onCopy()).then(() => {
      setDone(true);
      setTimeout(() => setDone(false), DONE_MS);
    });
  };
  return html`<button class=${`icon-button ${done ? "done" : ""}`} title=${title} aria-label=${title}
                      disabled=${disabled} onClick=${click}>${done ? CHECK : COPY}</button>`;
}
