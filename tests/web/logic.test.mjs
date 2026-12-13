// Tests of what the page decides, without a browser. Run with `node --test tests/web/`.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import {
  arrange,
  arrangeWaiting,
  describe,
  firstLines,
  linkify,
  merge,
  newApprovals,
  pickLanguage,
  sessionNames,
} from "../../agent_bus/web/logic.js";
import { TEXTS, translator } from "../../agent_bus/web/texts.js";

const agent = (client, session, task = "", machine = "pc") => ({ client, session, task, machine, folder: "x" });
const message = (id, fields = {}) => ({
  id,
  from: "claude@pc:a",
  to: "codex@pc:b",
  topic: "",
  body: "",
  reply_to: null,
  expects_reply: "",
  status: { state: "unread", read: 0, total: 1, answered: 0, recipients: [] },
  ...fields,
});
const ids = (threads) => threads.map((t) => [t.message.id, ...t.replies.map((r) => r.id)]);

test("addresses become links, and nothing else does", () => {
  assert.deepEqual(linkify("see https://a.b/c?d=1#e, then http://x.y."), [
    "see ",
    { url: "https://a.b/c?d=1#e" },
    ", then ",
    { url: "http://x.y" },
    ".",
  ]);
  assert.deepEqual(linkify("(https://a.b/c_(d)) `https://a.b`"), [
    "(",
    { url: "https://a.b/c_(d)" },
    ") `",
    { url: "https://a.b" },
    "`",
  ]);
  for (const text of ["javascript:alert(1)", "file:///etc/passwd", "<img src=x onerror=alert(1)>", "https://", ""]) {
    assert.deepEqual(linkify(text).filter((part) => typeof part !== "string"), [], text);
    assert.equal(linkify(text).join(""), text);
  }
});

test("a session is named by its client and task, or its short identifier", () => {
  const names = sessionNames({
    "codex@pc:01a2": agent("codex", "s1", "review"),
    "claude@pc:7ef6": agent("claude", "s2"),
    "copilot-cli@pc:9": agent("copilot-cli", "s3"),
    "copilot-vscode@pc:a": agent("copilot-vscode", "s5"),
    "opencode@pc:b": agent("opencode", "s6"),
    "claude@pc": agent("claude", "claude@pc"),
    "new-client@pc:1": agent("new-client", "s4", "x"),
  });
  assert.equal(names.get("codex@pc:01a2"), "Codex · review");
  assert.equal(names.get("claude@pc:7ef6"), "Claude · 7ef6");
  assert.equal(names.get("copilot-cli@pc:9"), "Copilot · 9");
  assert.equal(names.get("copilot-vscode@pc:a"), "Copilot (VS Code) · a");
  assert.equal(names.get("opencode@pc:b"), "OpenCode · b");
  assert.equal(names.get("claude@pc"), "Claude · pc");
  assert.equal(names.get("new-client@pc:1"), "new-client · x");
});

test("two sessions never share a name, but two names of a session can", () => {
  const names = sessionNames({
    "codex@pc:01": agent("codex", "s1", "review"),
    "codex@pc:02": agent("codex", "s2", "review"),
    "claude@pc:03": agent("claude", "s3", "docs"),
    "claude@pc:docs": agent("claude", "s3", "docs"),
    "claude@pc1:04": agent("claude", "s4", "", "pc1"),
    "claude@pc2:04": agent("claude", "s5", "", "pc2"),
  });
  assert.equal(names.get("codex@pc:01"), "Codex · review (01)");
  assert.equal(names.get("codex@pc:02"), "Codex · review (02)");
  assert.equal(names.get("claude@pc:03"), "Claude · docs");
  assert.equal(names.get("claude@pc:docs"), "Claude · docs");
  assert.notEqual(names.get("claude@pc1:04"), names.get("claude@pc2:04"));
});

test("replies go under their question, whatever their depth", () => {
  const list = [message(1), message(2), message(3, { reply_to: 1 }), message(4, { reply_to: 3 }), message(5, { reply_to: 2 })];
  assert.deepEqual(ids(arrange(list)), [[1, 3, 4], [2, 5]]);
});

test("a reply to a message that is not loaded stays at its own date", () => {
  assert.deepEqual(ids(arrange([message(8), message(9, { reply_to: 2 }), message(10, { reply_to: 9 })])), [[8], [9, 10]]);
});

test("waiting requests: approvals first, abandoned ones apart", () => {
  const state = (name) => ({ ...message(0).status, state: name });
  const request = (id, name, older = false) => message(id, { expects_reply: "one", older, status: state(name) });
  const list = [
    request(1, "unread", true),
    request(2, "waiting"),
    request(3, "needs_user"),
    message(4, { reply_to: 3 }),
    request(5, "needs_user", true),
  ];
  const { current, older } = arrangeWaiting(list);
  assert.deepEqual(ids(current), [[3, 4], [2]]);
  assert.deepEqual(ids(older), [[5], [1]]);
});

test("a waiting request that is itself a reply keeps its own entry", () => {
  const waiting = { ...message(0).status, state: "waiting" };
  const list = [
    message(1, { expects_reply: "one", older: false, status: waiting }),
    message(2, { expects_reply: "one", older: false, status: waiting, reply_to: 1 }),
  ];
  assert.deepEqual(ids(arrangeWaiting(list).current), [[1, 2], [2]]);
});

test("the state of a message in words", () => {
  const t = translator("en");
  const names = new Map([["codex@pc:b", "Codex"], ["claude@pc:a", "Claude"]]);
  const person = (reply, read = true, agent_id = "codex@pc:b") => ({ agent_id, reply, read });
  const say = (fields, state, people, counts = {}) =>
    describe(message(1, { ...fields, status: { state, read: 0, answered: 0, total: people.length, recipients: people, ...counts } }), names, t).text;
  const one = { expects_reply: "one" };
  const group = { to: "#wiki", expects_reply: "one" };
  const everyone = { to: "#wiki", expects_reply: "everyone" };
  assert.equal(say({}, "unread", [person("", false)]), "Not read yet");
  assert.equal(say({}, "read", [person("")]), "Read");
  assert.equal(say({ to: "#wiki" }, "unread", [person(""), person("", false)], { read: 1 }), "Read by 1 of 2");
  assert.equal(say({ to: "#wiki" }, "read", []), "No active session received it");
  assert.equal(say(one, "unread", [person("", false)]), "Not read yet");
  assert.equal(say(one, "waiting", [person("")]), "Waiting for Codex");
  assert.equal(say(one, "needs_user", [person("needs_user")]), "Codex waits for your approval");
  assert.equal(say(one, "answered", [person("answered")]), "Answered by Codex");
  assert.equal(say(one, "closed", [person("")]), "Closed");
  assert.equal(say(group, "waiting", [person(""), person("", false)], { read: 1 }), "Waiting for an answer · read by 1 of 2");
  assert.equal(say(group, "answered", [person("answered"), person("", false, "claude@pc:a")]), "Answered by Codex");
  assert.equal(say(everyone, "waiting", [person("answered"), person("answered"), person("")], { answered: 2 }), "2 of 3 answered");
  assert.equal(
    say(everyone, "needs_user", [person("answered", true, "claude@pc:a"), person("needs_user")], { answered: 1 }),
    "1 of 2 answered · Codex waits for your approval",
  );
});

test("long messages are cut at a line or a word", () => {
  assert.equal(firstLines("short\nmessage"), null);
  assert.equal(firstLines(Array.from({ length: 20 }, (_, i) => `line ${i}`).join("\n")).split("\n").length, 6);
  const cut = firstLines("word ".repeat(800));
  assert.ok(cut.length <= 600 && cut.endsWith("word"));
  assert.ok(firstLines("x".repeat(4000)).length <= 600);
  assert.equal(firstLines("a\nb\nc\nd\ne\nf\ng"), null); // hiding a single line would not help
});

test("only new approvals notify, and not those found when the page opens", () => {
  const approval = (reply) => ({ request: 1, reply, agent: "codex@pc:b" });
  assert.deepEqual(newApprovals(null, [approval(2)]), []);
  assert.deepEqual(newApprovals(new Set([2]), [approval(2), approval(5)]), [approval(5)]);
});

test("new pages are merged, and a hole in the history starts again", () => {
  const known = new Map([1, 2, 3].map((id) => [id, message(id)]));
  const changed = message(3, { seen: true });
  const merged = merge(known, [changed, message(4)], true);
  assert.deepEqual([...merged.keys()], [1, 2, 3, 4]);
  assert.equal(merged.get(3), changed);
  assert.deepEqual([...merge(known, [message(0), message(1)], true).keys()], [0, 1, 2, 3]);
  assert.deepEqual([...merge(known, [message(8), message(9)], true).keys()], [8, 9]);
  assert.deepEqual([...merge(known, [message(8)], false).keys()], [1, 2, 3, 8]); // nothing older exists: no hole
});

test("the page speaks the preferred language of the browser", () => {
  assert.equal(pickLanguage(["fr-CA", "en"]), "fr");
  assert.equal(pickLanguage(["en-GB", "fr"]), "en");
  assert.equal(pickLanguage(["de", "fr"]), "fr");
  assert.equal(pickLanguage(["de"]), "en");
  assert.equal(pickLanguage([]), "en");
});

test("both languages have the same texts, with the same blanks", () => {
  assert.deepEqual(Object.keys(TEXTS.fr).sort(), Object.keys(TEXTS.en).sort());
  const blanks = (text) => [...text.matchAll(/\{\w+\}/g)].map(String).sort();
  for (const key of Object.keys(TEXTS.en)) {
    assert.deepEqual(blanks(TEXTS.fr[key]), blanks(TEXTS.en[key]), key);
  }
  assert.equal(translator("en")("messages", { n: 1 }), "1 new message");
  assert.equal(translator("fr")("messages", { n: 2 }), "2 nouveaux messages");
  assert.throws(() => translator("en")("nothing"));
});

test("every text the page uses, and every error of the server, exists", () => {
  const source = (name) => readFileSync(new URL(`../../agent_bus/${name}`, import.meta.url), "utf8");
  const exists = (key) => key in TEXTS.en || `${key}_one` in TEXTS.en;
  const used = [...(source("web/app.js") + source("web/logic.js")).matchAll(/\bt\("(\w+)"/g)].map((m) => m[1]);
  assert.ok(used.length > 20);
  for (const key of used) assert.ok(exists(key), key);
  const errors = [...source("web.py").matchAll(/Refused\(HTTPStatus\.\w+, "(\w+)"\)/g)].map((m) => m[1]);
  assert.ok(errors.length > 5);
  for (const code of errors) assert.ok(exists(`error_${code}`), code);
});
