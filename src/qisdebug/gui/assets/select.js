import { h } from "preact";
import { useEffect, useLayoutEffect, useRef, useState } from "preact/hooks";
import htm from "htm";

const html = htm.bind(h);

export function Select({ id, label, value, options, placeholder, onChange }) {
  const root = useRef(null);
  const list = useRef(null);
  const [highlight, setHighlight] = useState(null);
  const selected = options.findIndex((option) => option.value === value);
  const active = highlight === null || !options.length ? null : Math.min(highlight, options.length - 1);
  const open = active !== null;
  const listId = `${id}-options`;
  const optionId = (index) => `${listId}-${index}`;

  useEffect(() => {
    if (!open) return;
    const dismiss = (event) => {
      if (!root.current?.contains(event.target)) setHighlight(null);
    };
    document.addEventListener("pointerdown", dismiss);
    document.addEventListener("focusin", dismiss);
    return () => {
      document.removeEventListener("pointerdown", dismiss);
      document.removeEventListener("focusin", dismiss);
    };
  }, [open]);

  useLayoutEffect(() => {
    if (active === null) return;
    const menu = list.current;
    const option = menu.children[active];
    const top = option.offsetTop;
    const bottom = top + option.offsetHeight;
    if (top < menu.scrollTop) menu.scrollTop = top;
    else if (bottom > menu.scrollTop + menu.clientHeight) menu.scrollTop = bottom - menu.clientHeight;
  }, [active]);

  const choose = (index) => {
    setHighlight(null);
    if (index !== selected) onChange(options[index].value);
  };

  const navigate = (event) => {
    const { key } = event;
    if (key === "Tab") {
      setHighlight(null);
      return;
    }
    if (open || ["ArrowDown", "ArrowUp", "Home", "End"].includes(key)) event.stopPropagation();
    switch (key) {
      case "ArrowDown": setHighlight(open ? Math.min(active + 1, options.length - 1) : Math.max(selected, 0)); break;
      case "ArrowUp": setHighlight(open ? Math.max(active - 1, 0) : (selected < 0 ? options.length - 1 : selected)); break;
      case "Home": setHighlight(0); break;
      case "End": setHighlight(options.length - 1); break;
      case "Escape": if (open) setHighlight(null); else return; break;
      case " ":
      case "Enter": if (open) choose(active); else return; break;
      default: return;
    }
    event.preventDefault();
  };

  return html`<div class="choice" ref=${root}>
    <button type="button" id=${id} class="choice-trigger" role="combobox"
            aria-label=${label} aria-expanded=${open} aria-controls=${listId}
            aria-activedescendant=${open ? optionId(active) : undefined} disabled=${!options.length}
            onKeyDown=${navigate}
            onClick=${(event) => {
              event.currentTarget.focus({ preventScroll: true });
              setHighlight(open ? null : Math.max(selected, 0));
            }}>
      <span class="choice-value" title=${options[selected]?.label}>${options[selected]?.label ?? placeholder}</span>
      <span class="choice-chevron" aria-hidden="true" />
    </button>
    <div id=${listId} class="choice-list" role="listbox" aria-label=${label} hidden=${!open} ref=${list}
         onMouseDown=${(event) => {
           if (event.target.closest('[role="option"]')) event.preventDefault();
         }}>
      ${options.map((option, index) => html`
        <div class=${`choice-option${active === index ? " highlighted" : ""}`}
             key=${option.value} id=${optionId(index)} role="option" aria-selected=${index === selected}
             onClick=${() => choose(index)}>
          <span class="choice-value" title=${option.label}>${option.label}</span>
          ${index === selected && html`<span class="choice-check" aria-hidden="true">✓</span>`}
        </div>`)}
    </div>
  </div>`;
}
