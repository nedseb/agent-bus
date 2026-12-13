// Tests of the formatting of messages. Run with `node --test tests/web/`.
import assert from "node:assert/strict";
import { test } from "node:test";

import { format, inline, linkify, plainText } from "../../agent_bus/web/format.js";

const text = (...parts) => ({ type: "text", parts });
const list = (ordered, ...items) => ({ type: "list", ordered, items });
const item = (...blocks) => ({ number: null, blocks });
const numbered = (number, ...blocks) => ({ number, blocks });

test("addresses become links, and nothing else does", () => {
  assert.deepEqual(linkify("see https://a.b/c?d=1#e, then http://x.y."), [
    "see ",
    { url: "https://a.b/c?d=1#e" },
    ", then ",
    { url: "http://x.y" },
    ".",
  ]);
  assert.deepEqual(linkify("(https://a.b/c_(d)) [https://a.b]"), [
    "(",
    { url: "https://a.b/c_(d)" },
    ") [",
    { url: "https://a.b" },
    "]",
  ]);
  for (const source of ["javascript:alert(1)", "file:///etc/passwd", "<img src=x onerror=alert(1)>", "https://", ""]) {
    assert.deepEqual(linkify(source).filter((part) => typeof part !== "string"), [], source);
    assert.equal(linkify(source).join(""), source);
  }
});

test("GitHub issues and pull requests get a short name", () => {
  const label = (url) => linkify(url)[0].label;
  assert.equal(label("https://github.com/owner/repo/pull/52"), "repo#52");
  assert.equal(label("https://github.com/owner/repo.js/issues/7"), "repo.js#7");
  assert.equal(label("https://github.com/owner/repo/issues/7#issuecomment-1"), "repo#7");
  for (const other of [
    "https://github.com/owner/repo",
    "https://github.com/owner/repo/pull/52/files",
    "https://github.com.evil.org/owner/repo/pull/52",
    "https://example.com/owner/repo/pull/52",
  ]) {
    assert.equal(label(other), undefined, other);
  }
});

test("code and bold text", () => {
  assert.deepEqual(inline("run `make ci`, **then** stop"), ["run ", { code: ["make ci"] }, ", ", { bold: ["then"] }, " stop"]);
  assert.deepEqual(inline("**see `a` at https://a.b**"), [{ bold: ["see ", { code: ["a"] }, " at ", { url: "https://a.b" }] }]);
  assert.deepEqual(inline("`**a**`"), [{ code: ["**a**"] }]);
  assert.deepEqual(inline("`https://github.com/o/r/pull/1`"), [{ code: [{ url: "https://github.com/o/r/pull/1" }] }]);
});

test("what is not recognized stays as written", () => {
  for (const source of ["a ` b", "**a", "** a **", "2 ** 3 ** 4", "``", "****", "<b>text</b>", "&amp;", "# title", "_a_", "a | b"]) {
    assert.deepEqual(format(source), [text(source)], source);
  }
});

test("paragraphs keep their line breaks", () => {
  assert.deepEqual(format("one\ntwo\n\n\nthree\n"), [text("one\ntwo"), text("three")]);
  assert.deepEqual(format("  a   b\n    c"), [text("  a   b\n    c")]);
  assert.deepEqual(format("a\r\nb"), [text("a\nb")]);
  assert.deepEqual(format(""), []);
});

test("bulleted and numbered lists", () => {
  assert.deepEqual(format("Two things:\n- one\n- `two`\nafter"), [
    text("Two things:"),
    list(false, item(text("one")), item(text({ code: ["two"] }))),
    text("after"),
  ]);
  assert.deepEqual(format("* a\n• b"), [list(false, item(text("a")), item(text("b")))]);
  assert.deepEqual(format("2. b\n3) c\n7. g"), [list(true, numbered(2, text("b")), numbered(3, text("c")), numbered(7, text("g")))]);
  assert.deepEqual(format("- a\n\n- b\n\n1. c"), [list(false, item(text("a")), item(text("b"))), list(true, numbered(1, text("c")))]);
});

test("what only looks like a list is not one", () => {
  for (const source of ["-5 degrees", "--- ", "1.5 times", "2026. A year", "*a*", "-"]) {
    assert.deepEqual(format(source), [text(source)], source);
  }
});

test("an item keeps its next lines and its own lists", () => {
  assert.deepEqual(format("- a\n  more\n  - b\n    - c\n- d\n\n  e"), [
    list(
      false,
      item(text("a\nmore"), list(false, item(text("b"), list(false, item(text("c")))))),
      item(text("d"), text("e")),
    ),
  ]);
  assert.deepEqual(format("1. a\n  - b\n2. c"), [list(true, numbered(1, text("a"), list(false, item(text("b")))), numbered(2, text("c")))]);
});

test("blocks of code are kept as they are", () => {
  assert.deepEqual(format("before\n```sh\n- a\n\n  **b**\n```\nafter"), [text("before"), { type: "code", text: "- a\n\n  **b**" }, text("after")]);
  assert.deepEqual(format("- a\n  ```\n  x\n    y\n  ```"), [list(false, item(text("a"), { type: "code", text: "x\n  y" }))]);
  assert.deepEqual(format("```\nnever closed"), [text("```\nnever closed")]);
});

test("a message made to nest endlessly is still shown", () => {
  const source = "- ".repeat(50000) + "x";
  assert.doesNotThrow(() => format(source));
  assert.equal(JSON.stringify(format(source)).match(/"list"/g).length <= 10, true);
  const start = performance.now();
  format("**a `b ".repeat(20000));
  format("```a\n".repeat(30000));
  format("https://a.b/" + ")".repeat(50000));
  format(`https://a/${")".repeat(1990)} `.repeat(200));
  format(`https://a/${")!".repeat(990)} `.repeat(200));
  format(Array.from({ length: 5000 }, (_, i) => " ".repeat(i % 50) + "- x\n").join("\n"));
  assert.ok(performance.now() - start < 2000);
});

test("titles lose their marks", () => {
  assert.equal(plainText("Merge `x` **now**: https://github.com/o/repo/pull/5"), "Merge x now: repo#5");
});
