// Turns the text of a message into parts, without HTML: the page builds elements from them. What is not recognized
// stays as its author wrote it.

const MAX_DEPTH = 8;

/** Split a text into strings and { url, label } for its http(s) addresses. */
export function linkify(text) {
  const parts = [];
  let from = 0;
  for (const match of text.matchAll(/https?:\/\/[^\s<>"`]{1,2000}/g)) {
    const url = withoutEnd(match[0]);
    if (!URL.canParse(url)) continue;
    if (match.index > from) parts.push(text.slice(from, match.index));
    const github = url.match(/^https:\/\/github\.com\/[\w.-]+\/([\w.-]+)\/(?:issues|pull)\/(\d+)(?:#.*)?$/);
    parts.push(github ? { url, label: `${github[1]}#${github[2]}` } : { url });
    from = match.index + url.length;
  }
  if (from < text.length) parts.push(text.slice(from));
  return parts;
}

/** Remove from an address the marks and the closing brackets that belong to the sentence, not opened inside it. */
function withoutEnd(address) {
  const count = (character) => address.split(character).length - 1;
  const extra = { ")": count(")") - count("("), "]": count("]") - count("[") };
  let end = address.length;
  for (; end > 0; end -= 1) {
    const last = address[end - 1];
    if (extra[last] > 0) extra[last] -= 1;
    else if (!".,;:!?'*".includes(last)) break;
  }
  return address.slice(0, end);
}

const CODE = /`([^`\n]+)`/g;
const BOLD = /\*\*(?=[^\s*]).{1,2000}?(?<=[^\s*])\*\*/g;

/** Split a text into strings, links, { code: parts } and { bold: parts }. */
export function inline(text) {
  const codes = [...text.matchAll(CODE)];
  const masked = text.replace(CODE, (code) => "x".repeat(code.length)); // nothing is interpreted inside code
  const parts = [];
  let at = 0;
  for (const bold of masked.matchAll(BOLD)) {
    const end = bold.index + bold[0].length;
    parts.push(...withCode(text, codes, at, bold.index), { bold: withCode(text, codes, bold.index + 2, end - 2) });
    at = end;
  }
  parts.push(...withCode(text, codes, at, text.length));
  return parts;
}

function withCode(text, codes, from, to) {
  const parts = [];
  let at = from;
  while (codes.length && codes[0].index < to) {
    const { 0: source, 1: code, index } = codes.shift(); // each is used once, in order
    const whole = linkify(code).map((part) => (part.url ? { url: part.url } : part));
    parts.push(...linkify(text.slice(at, index)), { code: whole });
    at = index + source.length;
  }
  parts.push(...linkify(text.slice(at, to)));
  return parts;
}

/** Return a text without marks, with short addresses: for titles. */
export function plainText(text) {
  const plain = (part) => {
    if (typeof part === "string") return part;
    return part.url ? (part.label ?? part.url) : (part.code ?? part.bold).map(plain).join("");
  };
  return inline(text).map(plain).join("");
}

const ITEM = /^( *)(?:[-*•]|(\d{1,3})[.)])( +)(?=\S)/;
const FENCE = /^ *```/;
const FENCE_END = /^ *``` *$/;
const indentOf = (line) => line.length - line.trimStart().length;
const unindent = (line, width) => line.slice(Math.min(width, indentOf(line)));

/**
 * Split a message into blocks: { type: "text", parts }, { type: "code", text } and { type: "list", ordered, items },
 * where an item is { number, blocks }.
 */
export function format(text) {
  return blocksOf(text.replace(/\r\n?/g, "\n").split("\n"), 0);
}

function blocksOf(lines, depth) {
  const blocks = [];
  let paragraph = [];
  const endParagraph = () => {
    if (paragraph.length) blocks.push({ type: "text", parts: inline(paragraph.join("\n")) });
    paragraph = [];
  };
  const lastFence = lines.findLastIndex((line) => FENCE_END.test(line));
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (i < lastFence && FENCE.test(line)) {
      const end = lines.findIndex((other, at) => at > i && FENCE_END.test(other));
      endParagraph();
      const code = lines.slice(i + 1, end).map((other) => unindent(other, indentOf(line)));
      blocks.push({ type: "code", text: code.join("\n") });
      i = end + 1;
    } else if (depth < MAX_DEPTH && ITEM.test(line)) {
      endParagraph();
      const { list, next } = readList(lines, i, depth);
      blocks.push(list);
      i = next;
    } else {
      if (line.trim()) paragraph.push(line);
      else endParagraph();
      i += 1;
    }
  }
  endParagraph();
  return blocks;
}

function readList(lines, start, depth) {
  const [, { length: indent }, first] = lines[start].match(ITEM);
  const ordered = first !== undefined;
  const items = [];
  let width = 0;
  let i = start;
  for (; i < lines.length; i += 1) {
    const line = lines[i];
    const mark = indentOf(line) <= indent ? line.match(ITEM) : null;
    if (mark && (mark[2] !== undefined) === ordered) {
      width = mark[0].length;
      items.push({ number: ordered ? Number(mark[2]) : null, lines: [line.slice(width)] });
    } else if (!mark && line.trim() && indentOf(line) > indent) {
      items.at(-1).lines.push(unindent(line, width));
    } else if (!line.trim() && goesOn(lines, i, indent, ordered)) {
      items.at(-1).lines.push("");
    } else {
      break;
    }
  }
  const list = { type: "list", ordered, items: items.map((item) => ({ number: item.number, blocks: blocksOf(item.lines, depth + 1) })) };
  return { list, next: i };
}

/** Tell whether the list continues after the blank lines that start at `from`. */
function goesOn(lines, from, indent, ordered) {
  const next = lines.slice(from, from + 5).find((line) => line.trim());
  if (next === undefined) return false;
  const mark = next.match(ITEM);
  return indentOf(next) > indent || (mark !== null && (mark[2] !== undefined) === ordered);
}
