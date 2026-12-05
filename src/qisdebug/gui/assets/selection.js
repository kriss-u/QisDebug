// Use the same per-line ranges to paint source selection and copy it.
export function sourceCodeFor(node) {
  const element = node?.nodeType === Node.ELEMENT_NODE ? node : node?.parentElement;
  return element?.closest(".source .code") || null;
}

function sourceRanges(selection, code) {
  if (!code || !selection?.rangeCount || selection.isCollapsed || !code.contains(selection.anchorNode)) return [];
  const selected = selection.getRangeAt(0);
  const lines = [];
  for (const element of code.querySelectorAll(".line .text")) {
    if (!selected.intersectsNode(element)) continue;
    const range = document.createRange();
    range.selectNodeContents(element);
    if (element.contains(selected.startContainer)) range.setStart(selected.startContainer, selected.startOffset);
    if (element.contains(selected.endContainer)) range.setEnd(selected.endContainer, selected.endOffset);
    lines.push({ element, range, text: range.toString() });
  }
  // Reaching the start of a row selects none of its characters. Empty rows
  // between two selected lines still belong to the selected source.
  const first = lines.findIndex((line) => line.text !== "");
  if (first < 0) return [];
  let end = lines.length;
  while (lines[end - 1].text === "") end -= 1;
  return lines.slice(first, end);
}

export function sourceSelectionText(selection, code) {
  return sourceRanges(selection, code).map(({ text }) => text).join("\n");
}

export function paintSourceSelection(code) {
  let painted = [];
  const properties = ["--selection-gutter", "--selection-width", "--selection-start", "--selection-end"];
  const clear = () => {
    for (const element of painted) {
      element.classList.remove("selected-text");
      for (const property of properties) element.style.removeProperty(property);
    }
    painted = [];
    code.removeAttribute("data-selection");
  };
  const repaint = () => {
    const ranges = sourceRanges(window.getSelection(), code);
    clear();
    if (!ranges.length) return;
    const width = code.scrollWidth;
    const lines = ranges.map(({ element, range }, index) => {
      const row = element.parentElement;
      const rowBounds = row.getBoundingClientRect();
      const codeLeft = element.getBoundingClientRect().left;
      const gutter = codeLeft - rowBounds.left;
      const selectionWidth = Math.max(width, rowBounds.width) - gutter;
      const bounds = range.getBoundingClientRect();
      const prefix = document.createRange();
      prefix.setStart(element, 0);
      prefix.setEnd(range.startContainer, range.startOffset);
      const suffix = document.createRange();
      suffix.setStart(range.endContainer, range.endOffset);
      suffix.setEnd(element, element.childNodes.length);
      return {
        row,
        values: [
          gutter, selectionWidth,
          index > 0 || !prefix.toString() ? 0 : bounds.left - codeLeft,
          index < ranges.length - 1 || !suffix.toString() ? selectionWidth : bounds.right - codeLeft,
        ],
      };
    });
    for (const { row, values } of lines) {
      properties.forEach((property, index) => row.style.setProperty(property, `${values[index]}px`));
      row.classList.add("selected-text");
      painted.push(row);
    }
    if (lines.length) code.setAttribute("data-selection", "");
  };
  document.addEventListener("selectionchange", repaint);
  document.fonts?.addEventListener("loadingdone", repaint);
  const resize = new ResizeObserver(repaint);
  resize.observe(code);
  repaint();
  return () => {
    document.removeEventListener("selectionchange", repaint);
    document.fonts?.removeEventListener("loadingdone", repaint);
    resize.disconnect();
    clear();
  };
}
