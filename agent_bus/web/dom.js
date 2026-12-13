// Builds and updates elements. What comes from agents only goes through text nodes.

export function h(tag, properties = {}, ...children) {
  const element = document.createElement(tag);
  for (const [name, value] of Object.entries(properties)) {
    if (value === undefined || value === null || value === false) continue;
    if (name.startsWith("on")) element.addEventListener(name.slice(2), value);
    else if (name === "class") element.className = value;
    else element.setAttribute(name, value === true ? "" : value);
  }
  element.append(...present(children));
  return element;
}

const present = (children) => children.flat(Infinity).filter((child) => child !== null && child !== undefined && child !== false && child !== "");

/** Make `children` the content of `parent` without touching those already in place. */
export function sync(parent, ...children) {
  const wanted = present(children);
  // First what leaves: otherwise what follows it would move, and lose the focus
  const staying = new Set(wanted);
  for (const child of [...parent.childNodes]) if (!staying.has(child)) child.remove();
  wanted.forEach((child, index) => {
    if (parent.childNodes[index] !== child) parent.insertBefore(child, parent.childNodes[index] ?? null);
  });
}

const cache = new Map(); // key -> { content, element }: an element lives as long as its content is the same
let used = new Set();

/** Return the element of `key`, built again only when `content` has changed. */
export function keep(key, content, build) {
  const text = JSON.stringify(content);
  let entry = cache.get(key);
  if (entry?.content !== text) {
    const before = entry?.element;
    entry = { content: text, element: build() };
    cache.set(key, entry);
    if (before) restore(before, entry.element);
  }
  used.add(key);
  return entry.element;
}

/** Forget the elements that were not asked for since the last call. */
export function forgetUnused() {
  for (const key of cache.keys()) if (!used.has(key)) cache.delete(key);
  used = new Set();
}

/** Keep what the user opened and focused when an element is replaced. */
function restore(before, after) {
  const all = (element, selector) => [...(element.matches(selector) ? [element] : []), ...element.querySelectorAll(selector)];
  const opened = all(before, "details");
  all(after, "details").forEach((details, i) => (details.open = opened[i]?.open ?? false));
  if (!before.contains(document.activeElement)) return;
  // Among those of its kind: unfolding a message adds links before its button
  const kind = document.activeElement.localName;
  const index = all(before, kind).indexOf(document.activeElement);
  queueMicrotask(() => all(after, kind)[index]?.focus({ preventScroll: true }));
}
