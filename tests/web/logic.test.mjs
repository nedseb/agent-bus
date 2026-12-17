// Tests of what the page decides, without a browser. Run with `node --test tests/web/`.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

import {
  address,
  approvalEntries,
  besideClient,
  decisionsAwaited,
  announced,
  firstLines,
  lineColor,
  newDecisions,
  peopleNames,
  pickLanguage,
  progress,
  readAddress,
  recipientOf,
  replyChoices,
  replyTarget,
  resendTo,
  sessionNames,
  sessionsAwaiting,
  stops,
  subjectChange,
  topicChoices,
  who,
  worthNotice,
} from "../../agent_bus/web/logic.js";
import { TEXTS, translator } from "../../agent_bus/web/texts.js";

const agent = (client, session, task = "", fields = {}) => ({
  client,
  session,
  task,
  title: "",
  machine: "pc",
  folder: "x",
  since: 7,
  ...fields,
});
const labels = { when: (seconds) => `at ${seconds}` };
const texts = (names) => Object.fromEntries([...names].map(([id, { text }]) => [id, text]));

test("a session is named by its task, or its title, or its folder and first time", () => {
  const names = sessionNames(
    {
      "codex@pc:1": agent("codex", "s1", "review", { title: "Review of the installer" }),
      "codex@pc:2": agent("codex", "s2", "", { title: "Review of the installer" }),
      "claude@pc:3": agent("claude", "s3"),
      "copilot-cli@pc:4": agent("copilot-cli", "s4"),
      "copilot-vscode@pc:5": agent("copilot-vscode", "s5", "docs"),
      "opencode@pc:6": agent("opencode", "s6", "", { folder: "" }),
      "new-client@pc:7": agent("new-client", "s7", "docs"),
    },
    labels,
  );
  assert.deepEqual(texts(names), {
    "codex@pc:1": "Codex · review",
    "codex@pc:2": "Codex · Review of the installer",
    "claude@pc:3": "Claude · x, at 7",
    "copilot-cli@pc:4": "Copilot · x, at 7",
    "copilot-vscode@pc:5": "Copilot (VS Code) · docs",
    "opencode@pc:6": "OpenCode · pc, at 7",
    "new-client@pc:7": "new-client · docs",
  });
  assert.deepEqual(names.get("codex@pc:1"), { client: "Codex", name: "review", text: "Codex · review" });
});

test("a long title is cut in the name", () => {
  const name = (title) => sessionNames({ a: agent("codex", "s1", "", { title }) }, labels).get("a").name;
  assert.equal(name("a".repeat(60)), "a".repeat(60));
  assert.equal(name(`${"word ".repeat(11)}words and more`), `${"word ".repeat(11).trim()}…`);
  assert.equal(name("a".repeat(61)), `${"a".repeat(59)}…`);
  assert.equal(name("😀".repeat(61)), `${"😀".repeat(59)}…`);
});

test("two sessions never share a name, but two names of a session can", () => {
  const names = sessionNames(
    {
      "codex@pc:01": agent("codex", "s1", "review", { since: 1 }),
      "codex@pc:02": agent("codex", "s2", "review", { since: 2 }),
      "codex@pc:03": agent("codex", "s3", "", { title: "Same", since: 3 }),
      "claude@pc:04": agent("claude", "s4", "", { title: "Same", since: 4 }),
      "claude@pc:05": agent("claude", "s5", "docs"),
      "claude@pc:docs": agent("claude", "s5", "docs"),
      "claude@pc1:06": agent("claude", "s6", "", { machine: "pc1" }),
      "claude@pc2:06": agent("claude", "s7", "", { machine: "pc2" }),
    },
    labels,
  );
  assert.deepEqual(texts(names), {
    "codex@pc:01": "Codex · review (at 1)",
    "codex@pc:02": "Codex · review (at 2)",
    "codex@pc:03": "Codex · Same",
    "claude@pc:04": "Claude · Same",
    "claude@pc:05": "Claude · docs",
    "claude@pc:docs": "Claude · docs",
    "claude@pc1:06": "Claude · claude@pc1:06",
    "claude@pc2:06": "Claude · claude@pc2:06",
  });
});

const agents = {
  "claude@pc:a": agent("claude", "sa", "web page"),
  "claude@pc:b": agent("claude", "sb", "measures"),
  "claude@pc:a2": agent("claude", "sa", "web page"),
  "codex@pc:c": agent("codex", "sc", "installer"),
  "copilot-cli@pc:d": agent("copilot-cli", "sd"),
};
const names = sessionNames(agents, labels);
const t = translator("en");
const conversation = (fields) => ({ id: 1, to: "", people: ["claude@pc:a", "codex@pc:c"], count: 1, pending: [], approvals: [], ...fields });

test("in a conversation the client is enough, unless two of its sessions take part", () => {
  const short = (ids) => Object.fromEntries(peopleNames(ids, names, agents));
  assert.deepEqual(short(["claude@pc:a", "codex@pc:c", "claude@pc:a2"]), {
    "claude@pc:a": { client: "Claude", detail: "" },
    "codex@pc:c": { client: "Codex", detail: "" },
    "claude@pc:a2": { client: "Claude", detail: "" },
  });
  assert.deepEqual(short(["claude@pc:a", "claude@pc:b", "codex@pc:c"]), {
    "claude@pc:a": { client: "Claude", detail: "web page" },
    "claude@pc:b": { client: "Claude", detail: "measures" },
    "codex@pc:c": { client: "Codex", detail: "" },
  });
  assert.deepEqual(short(["gone@pc:x"]), { "gone@pc:x": { client: "gone@pc:x", detail: "" } });
});

test("who takes part in a conversation, in words", () => {
  const say = (fields, language = "en") => who(conversation(fields), names, agents, translator(language), language);
  assert.equal(say({}), "Claude and Codex");
  assert.equal(say({ count: 3 }), "Claude and Codex, 3 messages");
  assert.equal(say({ count: 3 }, "fr"), "Claude et Codex, 3 messages");
  assert.equal(say({ people: ["claude@pc:a", "codex@pc:c", "copilot-cli@pc:d"] }), "Claude, Codex, and Copilot");
  assert.equal(say({ people: ["claude@pc:a", "claude@pc:b", "codex@pc:c"] }), "2 Claude and Codex");
  assert.equal(say({ people: ["claude@pc:a", "claude@pc:a2"] }), "Claude");
  assert.equal(say({ to: "#wiki", people: ["claude@pc:a"] }), "Claude to the group wiki");
  // The page adds a label to these conversations: see toAll
  assert.equal(say({ to: "all", people: ["claude@pc:a", "codex@pc:c"], count: 2 }), "Claude, 2 messages");
  assert.equal(say({ to: "#wiki", count: 2 }), "Claude to the group wiki, 2 messages");
});

const pending = (fields) => ({ request: 1, to: "codex@pc:c", expects_reply: "one", answered: 0, total: 1, missing: ["codex@pc:c"], waits_for: "recipient", ...fields });
const everyone = (answered, missing, total = answered + missing.length) =>
  pending({ to: "#wiki", expects_reply: "everyone", answered, total, missing, waits_for: "everyone" });
const anyone = (fields) => pending({ to: "#wiki", waits_for: "anyone", ...fields });

test("what a conversation waits for, in words", () => {
  const say = (...list) => progress(conversation({ pending: list }), names, agents, t, "en");
  assert.equal(say(), "");
  assert.equal(say(pending()), "Waiting for Codex");
  assert.equal(say(pending({ to: "user", missing: ["user"], waits_for: "user" })), "Waiting for your reply");
  assert.equal(say(anyone({ total: 3, missing: ["codex@pc:c", "claude@pc:b", "copilot-cli@pc:d"] })), "Waiting for an answer");
  assert.equal(say(pending({ waits_for: "anyone" })), "Waiting for an answer", "the server says who must reply");
  assert.equal(say(everyone(2, ["codex@pc:c"])), "2 of 3 replies, missing: Codex");
  assert.equal(say(everyone(0, ["codex@pc:c", "copilot-cli@pc:d"])), "0 of 2 replies, missing: Codex and Copilot");
  assert.equal(say(everyone(1, ["claude@pc:a", "claude@pc:b"])), "1 of 3 replies, missing: 2 Claude");
  assert.equal(say(pending({ missing: [] })), ""); // the only person asked waits for the user
  assert.equal(say(everyone(2, [], 3)), "2 of 3 replies");
  assert.equal(say(pending(), everyone(2, ["codex@pc:c"])), "2 of 3 replies, missing: Codex"); // the last request
});

test("each missing reply has its stop", () => {
  const of = (...list) => stops(conversation({ pending: list }), names, agents, t);
  const texts = (...list) => of(...list).missing.map((stop) => stop.text);
  assert.deepEqual(of(), { answered: 0, missing: [] });
  assert.deepEqual(of(pending()), { answered: 1, missing: [{ agent: "codex@pc:c", text: "Reply expected from Codex" }] }); // the question itself
  assert.deepEqual(of(everyone(2, ["codex@pc:c"])), { answered: 2, missing: [{ agent: "codex@pc:c", text: "Reply expected from Codex" }] });
  assert.deepEqual(texts(anyone({ total: 2, missing: ["codex@pc:c", "claude@pc:b"] })), ["A reply is expected"]);
  assert.deepEqual(texts(pending({ waits_for: "anyone" })), ["A reply is expected"], "the server says who must reply");
  assert.deepEqual(of(pending({ expects_reply: "everyone", answered: 3 })).answered, 1, "the server says it is not for everyone");
  assert.deepEqual(texts(everyone(0, ["claude@pc:a", "claude@pc:b"])), ["Reply expected from Claude (web page)", "Reply expected from Claude (measures)"]);
  const many = Array.from({ length: 7 }, (_, i) => `codex@pc:${i}`);
  assert.deepEqual(of(everyone(1, many.slice(0, 5))).missing.length, 5);
  assert.deepEqual(of(everyone(0, many)), { answered: 0, missing: [{ agent: null, text: "7 replies expected" }] });
  assert.deepEqual(texts(pending({ to: "#wiki", total: 0, missing: [] })), []); // nobody received it
  assert.deepEqual(texts(pending(), everyone(0, ["codex@pc:c"])), ["Reply expected from Codex"]); // one stop per person
  assert.deepEqual(of(pending({ to: "user", missing: ["user"], waits_for: "user" })).missing, [{ agent: "user", text: "Your reply is expected" }]);
});

test("a subject is shown again only when it changes", () => {
  assert.equal(subjectChange("Login", "Login"), false);
  assert.equal(subjectChange("Login", "Re: login"), false);
  assert.equal(subjectChange("RE: re: Login", "Login"), false);
  assert.equal(subjectChange("Login", ""), false);
  assert.equal(subjectChange("Login", "Installer"), true);
});

test("long messages are cut at a line or a word", () => {
  assert.equal(firstLines("short\nmessage"), null);
  assert.equal(firstLines(Array.from({ length: 20 }, (_, i) => `line ${i}`).join("\n")).split("\n").length, 6);
  const cut = firstLines("word ".repeat(800));
  assert.ok(cut.length <= 601 && cut.endsWith("word…"));
  assert.ok(firstLines("x".repeat(4000)).length <= 601);
  assert.equal(firstLines("a\nb\nc\nd\ne\nf\ng"), null); // hiding a single line would not help
  const code = `\`\`\`sh\n${"line\n".repeat(20)}\`\`\``;
  assert.ok(firstLines(code).endsWith("line\n```")); // a block that is cut stays a block
});

const state = {
  conversations: [
    { id: 1, title: "Merge it?", group: "approval", topic: "wiki", at: 90, approvals: [{ request: 1, reply: 2, agent: "codex@pc:c", at: 30 }, { request: 3, reply: 4, agent: "claude@pc:a", at: 40 }], questions: [{ message: 6, agent: "claude@pc:b", at: 35 }] },
    { id: 7, title: "Which name?", group: "approval", topic: "api", at: 60, approvals: [], questions: [{ message: 8, agent: "claude@pc:b", at: 60 }] },
    { id: 5, title: "News", group: "recent", topic: "wiki", at: 95, approvals: [], questions: [] },
  ],
  awaited: {
    approvals: [
      { request: 1, reply: 2, agent: "codex@pc:c", at: 30, conversation: 1 },
      { request: 3, reply: 4, agent: "claude@pc:a", at: 40, conversation: 1 },
    ],
    waits: [
      { id: 2, agent: "codex@pc:c", question: "Publish?", gone: false, session: "sc", created_at: 20, topics: ["wiki"] },
      { id: 3, agent: "codex@pc:c", question: "Rename?", gone: true, session: "sx", created_at: 50, topics: [] },
    ],
    messages: [
      { message: 8, agent: "claude@pc:b", at: 60, conversation: 7, question: true },
      { message: 9, agent: "codex@pc:c", at: 70, conversation: 5, question: false },
    ],
  },
};

test("what waits for the user, oldest first, in the tabs it belongs to", () => {
  const entries = (kind, value = "") => approvalEntries(state, { kind, value }).map((e) => e.key);
  assert.deepEqual(entries("all"), ["wait/2", "message/1", "wait/3", "message/7"]);
  assert.deepEqual(entries("topic", "wiki"), ["wait/2", "message/1", "message/7"]);
  assert.deepEqual(entries("session", "sx"), ["message/1", "wait/3", "message/7"]); // the server chose the conversations
  const [wait, message, , question] = approvalEntries(state, { kind: "all", value: "" });
  assert.deepEqual([wait.title, wait.agents, wait.at], ["Publish?", ["codex@pc:c"], 20]);
  assert.deepEqual([message.title, message.agents, message.at], ["Merge it?", ["codex@pc:c", "claude@pc:a"], 30]);
  assert.deepEqual([message.question, question.question, question.agents], [false, true, ["claude@pc:b"]]);
});

test("decisions of the user come from replies and from reports", () => {
  const decisions = decisionsAwaited(state.awaited);
  assert.deepEqual(decisions, [
    { key: "reply 2", agent: "codex@pc:c", gone: false, session: undefined, target: "message/1" },
    { key: "reply 4", agent: "claude@pc:a", gone: false, session: undefined, target: "message/1" },
    { key: "wait 2", agent: "codex@pc:c", gone: false, session: "sc", target: "wait/2" },
    { key: "wait 3", agent: "codex@pc:c", gone: true, session: "sx", target: "wait/3" },
    { key: "message 8", agent: "claude@pc:b", gone: false, session: undefined, written: true, target: "message/7" },
  ]);
  assert.equal(sessionsAwaiting(decisions, agents), 4); // Codex waits in two ways
  assert.equal(sessionsAwaiting(decisions, {}), 5);
  assert.deepEqual(worthNotice(state.awaited).map(({ key }) => key), ["reply 2", "reply 4", "wait 2", "wait 3", "message 8", "message 9"]);
});

test("only decisions that were not known are new, and none when the page opens", () => {
  const decision = (key) => ({ key, agent: "a", target: "wait/2" });
  assert.deepEqual(newDecisions(null, [decision("wait 2")]), []);
  assert.deepEqual(newDecisions(new Set(["wait 2"]), [decision("wait 2"), decision("reply 2")]), [decision("reply 2")]);
});

const bus = {
  agents: { ...agents, "codex@pc:old": agent("codex", "sc"), "claude@pc:gone": agent("claude", "gone") },
  topics: [{ name: "wiki" }, { name: "empty" }],
  sessions: [
    { id: "claude@pc:a", state: "working", topics: ["wiki"], reachable: true, wake: "" },
    { id: "claude@pc:b", state: "watching", topics: [], reachable: true, wake: "" },
    { id: "codex@pc:c", state: "offline", topics: ["wiki"], reachable: true, wake: "group" },
    { id: "copilot-cli@pc:d", state: "offline", topics: ["wiki"], reachable: false, wake: "" },
    { id: "codex@pc:f", state: "unreported", topics: [], reachable: true, wake: "" },
    { id: "antigravity@pc:g", state: "client_open", topics: [], reachable: true, wake: "" },
    { id: "antigravity@pc:h", state: "client_open", topics: [], reachable: false, wake: "" },
    { id: "vscode@pc:e", state: "idle", topics: ["wiki"], reachable: true, wake: "direct" },
  ],
};
bus.agents["codex@pc:f"] = agent("codex", "sf");
bus.agents["antigravity@pc:g"] = agent("antigravity", "sg");
bus.agents["antigravity@pc:h"] = agent("antigravity", "sh");
bus.agents["vscode@pc:e"] = agent("copilot-vscode", "se");

test("a new message goes by default to what the tab shows", () => {
  const to = (kind, value = "") => recipientOf({ kind, value }, bus);
  assert.equal(to("topic", "wiki"), "#wiki");
  assert.equal(to("topic", "unlisted"), "");
  assert.equal(to("session", "sc"), "codex@pc:c");
  assert.equal(to("session", "unknown"), "");
  assert.equal(to("all"), ""); // the user must choose to write to everyone
});

const written = (id, from, to) => ({ id, from, to });

test("a reply goes to the last agent that wrote, or to the group", () => {
  const choose = (...messages) => replyChoices({ messages }, bus);
  assert.deepEqual(choose(written(1, "codex@pc:c", "claude@pc:a"), written(2, "claude@pc:a", "codex@pc:c")), {
    choices: ["claude@pc:a", "codex@pc:c"],
    proposed: "claude@pc:a",
  });
  assert.equal(choose(written(1, "codex@pc:c", "user"), written(2, "user", "codex@pc:c")).proposed, "codex@pc:c");
  assert.deepEqual(choose(written(1, "user", "#wiki")), { choices: ["#wiki"], proposed: "#wiki" });
  assert.deepEqual(choose(written(1, "user", "all"), written(2, "codex@pc:c", "user")), { choices: ["all", "codex@pc:c"], proposed: "codex@pc:c" });
  assert.equal(choose(written(1, "user", "claude@pc:a")).proposed, "claude@pc:a");
  assert.deepEqual(choose(written(1, "codex@pc:old", "user")).choices, ["codex@pc:c"]); // renamed since
  assert.deepEqual(choose(written(1, "codex@pc:deleted", "user")), { choices: [], proposed: "" });
});

test("a reply answers the question of its recipient, or follows its last message", () => {
  const messages = [written(1, "codex@pc:old", "user"), written(2, "codex@pc:c", "user"), written(3, "claude@pc:a", "codex@pc:c")];
  const target = (to, questions = []) => replyTarget({ messages, questions }, to, bus);
  const question = { message: 1, agent: "codex@pc:old", at: 0 };
  assert.deepEqual(target("codex@pc:c", [question]), { message: 1, answers: true });
  assert.deepEqual(target("codex@pc:c"), { message: 2, answers: false });
  assert.deepEqual(target("claude@pc:a", [question]), { message: 3, answers: false });
  assert.deepEqual(target("claude@pc:b"), { message: 3, answers: false }); // it has not written
  assert.deepEqual(target("#wiki", [question]), { message: 3, answers: false });
});

test("a message names the session that wrote it when it has a title, or when its client is not enough", () => {
  const known = { a: agent("claude", "s1", "", { title: "Login page" }), b: agent("claude", "s2"), c: agent("codex", "s3"), d: agent("codex", "s4", "review") };
  const named = sessionNames(known, labels);
  const beside = (id, ...others) => besideClient(id, peopleNames([id, ...others], named, known), named, known);
  assert.equal(beside("a"), "Login page");
  assert.equal(beside("d"), "review");
  assert.equal(beside("b"), "");
  assert.equal(beside("b", "a"), "x, at 7");
  assert.equal(beside("user"), "");
});

test("the user can send again what nobody read", () => {
  const message = (id, from, to, undelivered = true) => ({ id, from, to, undelivered });
  const to = (...messages) => resendTo(messages[0], messages, bus);
  assert.equal(to(message(1, "user", "codex@pc:c")), "codex@pc:c");
  assert.equal(to(message(1, "user", "codex@pc:old")), "codex@pc:c"); // renamed since
  assert.equal(to(message(1, "user", "#wiki")), "#wiki");
  assert.equal(to(message(1, "user", "codex@pc:c", false)), "");
  assert.equal(to(message(1, "claude@pc:a", "codex@pc:c")), ""); // only its author could
  assert.equal(to(message(1, "user", "codex@pc:deleted")), "");
  assert.equal(to(message(1, "user", "codex@pc:old"), message(2, "user", "codex@pc:c", false)), ""); // already done
  assert.equal(to(message(1, "user", "codex@pc:c"), message(2, "user", "claude@pc:a")), "codex@pc:c");
});

test("the page says when a message will be read, and what the server can wake", () => {
  const one = (agent, wake, reason = "", background = false) => ({ key: `k-${agent}`, agent, wake, reason, background });
  const say = (to, ...recipients) => announced({ recipients, nobody: !recipients.length, background: true }, to, bus, t);
  assert.deepEqual(Object.values(say("claude@pc:a", one("claude@pc:a", "", "working"))).slice(0, 2), [t("readWorking"), ""]);
  assert.deepEqual(Object.values(say("codex@pc:c", one("codex@pc:c", "yes"))).slice(0, 2), [t("readAway"), "Wake it now"]);
  assert.equal(say("vscode@pc:e", one("vscode@pc:e", "maybe")).wake, t("wakeMaybe"));
  assert.equal(say("claude@pc:gone", one("claude@pc:gone", "", "absent")).text, t("readOffline"));
  const group = say("#wiki", one("claude@pc:b", "", "watching"), one("codex@pc:c", "yes", "", true), one("vscode@pc:e", "", "direct_only"));
  assert.deepEqual([group.text, group.wake, group.background], ["3 sessions will receive it.", "Wake the one that can be woken", true]);
  assert.deepEqual(group.woken, ["codex@pc:c"]);
  // The server says whether a wake-up runs in the background, whatever each recipient says
  const answer = (background, recipient) => announced({ recipients: [recipient], nobody: false, background }, "#wiki", bus, t);
  assert.equal(answer(false, one("codex@pc:c", "yes", "", true)).background, false);
  assert.equal(answer(true, one("codex@pc:c", "yes", "", false)).background, true);
  assert.deepEqual(group.kept, [
    { agent: "claude@pc:b", reason: t("reason_watching") },
    { agent: "vscode@pc:e", reason: t("reason_direct_only") },
  ]);
  assert.deepEqual(Object.values(say("#empty")).slice(0, 2), [t("receivedByNobody"), ""]);
  assert.deepEqual(announced(null, "#wiki", bus, t), { text: "", wake: "", background: false, woken: [], kept: [] });
});

test("addresses of the page, old ones included", () => {
  const all = { kind: "all", value: "" };
  for (const [hash, tab, open] of [
    ["", all, null],
    ["#all", all, null],
    ["#waiting", all, null],
    ["#nothing/x", all, null],
    ["#topic/wiki", { kind: "topic", value: "wiki" }, null],
    ["#topic/%E0%A4%A", all, null],
    ["#topic/", all, null],
    ["#topic/wiki/message/12", { kind: "topic", value: "wiki" }, "message/12"],
    ["#all/message/12", all, "message/12"],
    ["#all/wait/3", all, "wait/3"],
    ["#topic/wiki/new", { kind: "topic", value: "wiki" }, "new"],
    ["#all/new/3", all, null],
    ["#all/message/x", all, null],
    ["#all/other/3", all, null],
    ["#session/a%2Fb%3Ac/message/1", { kind: "session", value: "a/b:c" }, "message/1"],
  ]) {
    assert.deepEqual(readAddress(hash), { tab, open }, hash);
  }
  for (const [tab, open] of [[all, null], [all, "wait/3"], [{ kind: "session", value: "a/b:é" }, "message/1"], [{ kind: "topic", value: "wiki" }, null]]) {
    assert.deepEqual(readAddress(address(tab, open)), { tab, open });
  }
});

test("a topic always has the same color, and no topic has none", () => {
  assert.equal(lineColor(""), "");
  assert.equal(lineColor("wiki"), lineColor("wiki"));
  const colors = new Set(Array.from({ length: 50 }, (_, i) => lineColor(`topic-${i}`)));
  assert.deepEqual([...colors].sort(), ["line-1", "line-2", "line-3", "line-4", "line-5"]);
  const few = (...topics) => new Set(topics.map(lineColor)).size;
  assert.equal(few("api", "backup", "website"), 3);
  assert.ok(few("docs", "frontend", "backend", "infra") >= 3);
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
  assert.equal(translator("en")("messageCount", { n: 1 }), "1 message");
  assert.equal(translator("fr")("messageCount", { n: 2 }), "2 messages");
  assert.throws(() => translator("en")("nothing"));
});

test("the page has the texts that it uses, those that the server tells, and every error of the server, and no other", () => {
  const source = (name) => readFileSync(new URL(`../../agent_bus/${name}`, import.meta.url), "utf8");
  const refused = [...source("web.py").matchAll(/Refused\(HTTPStatus\.\w+, "(\w+)"\)/g), ...source("lifetime.py").matchAll(/NotRemindable\("(\w+)"\)/g)];
  const errors = refused.map((m) => `error_${m[1]}`);
  assert.ok(errors.length > 5);
  const reasons = source("waking.py").match(/^REASONS = \(([^)]*)\)/m)[1].match(/\w+/g).map((reason) => `reason_${reason}`);
  const told = [...source("lifetime.py").matchAll(/"((?:you|person)[A-Z]\w+)"/g)].map((m) => m[1]).concat(reasons); // what the server tells
  assert.ok(told.length >= 8);
  const scripts = source("web/app.js") + source("web/logic.js") + told.map((key) => `"${key}"`).join();
  const used = [...scripts.matchAll(/\bt\(\s*"(\w+)"/g)].map((m) => m[1]).concat(told);
  assert.ok(used.length > 20);
  const texts = new Set(Object.keys(TEXTS.en).map((key) => key.replace(/_(one|other)$/, "")));
  for (const key of [...used, ...errors]) assert.ok(texts.has(key), key);
  for (const key of texts) assert.ok(scripts.includes(`"${key}"`) || errors.includes(key) || key === "error_unreachable", `${key} is not used`);
});


test("each topic says whether the session follows it, and who decides", () => {
  const session = { topics: ["cours", "steamicc"], choices: { steamicc: "member", wiki: "left" } };
  assert.deepEqual(topicChoices(session, [{ name: "steamicc" }, { name: "docs" }, { name: "cours" }]), [
    { name: "cours", choice: "agent", follows: true },
    { name: "docs", choice: "agent", follows: false },
    { name: "steamicc", choice: "member", follows: true },
    { name: "wiki", choice: "left", follows: false },
  ]);
  assert.deepEqual(topicChoices({ topics: [], choices: {} }, []), []);
});
