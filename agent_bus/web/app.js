// The page: asks the bus for its state, and shows it.

import { forgetUnused, h, keep, sync } from "./dom.js";
import { format, inline, plainText } from "./format.js";
import {
  address,
  approvalEntries,
  besideClient,
  decisionsAwaited,
  announced,
  firstLines,
  isGroup,
  lineColor,
  listPeople,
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
  USER,
  who,
  worthNotice,
} from "./logic.js";
import { translator } from "./texts.js";

const VISIBLE_DELAY = 2000;
const HIDDEN_DELAY = 10000;
const FINISHED = 50; // finished conversations to ask for, and to add each time the user wants older ones

const language = pickLanguage(navigator.languages ?? []);
const t = translator(language);
const formats = {
  time: new Intl.DateTimeFormat(language, { hour: "2-digit", minute: "2-digit" }),
  day: new Intl.DateTimeFormat(language, { day: "numeric", month: "short" }),
  full: new Intl.DateTimeFormat(language, { dateStyle: "full", timeStyle: "medium" }),
};
const $ = (id) => document.getElementById(id);
const list = $("list");
const talk = $("talk");
const wide = matchMedia("(min-width: 801px)"); // the list and a conversation side by side: same width in style.css

let place = readAddress(location.hash); // the selected tab, and what is open: "message/12", "wait/3", "new" or null
let followed = null; // session that has its own tab
let part = "session"; // what the tab of a session shows: everything, or only what it "sent" or "received"
let archived = localStorage.getItem("archived") !== "hidden"; // whether the list shows archived conversations
let chosen = false; // the user just changed what the list shows: what appears is not new
let data = null; // last state received
let shown = null; // tab and open message that `data` answers to
let names = new Map();
let limit = FINISHED;
let etag = "";
let awaited = null; // what already waited for the user, or was written to them
let lostSince = null;
let timer = 0;
let request = null; // current poll, aborted when the user goes elsewhere
let day = "";
const expanded = new Set(); // long messages shown whole
const drafts = new Map(); // what the user writes, for each conversation and for a new message
const reported = new Map(); // conversation -> last message already reported as seen

// Words and small elements

const dateOf = (seconds) => new Date(seconds * 1000);

/** Write a time of today, or a date; with `hours`, always the time. */
function when(seconds, hours = false) {
  const date = dateOf(seconds);
  const yesterday = new Date();
  yesterday.setDate(yesterday.getDate() - 1);
  const time = formats.time.format(date);
  if (date.toDateString() === new Date().toDateString()) return time;
  const name = date.toDateString() === yesterday.toDateString() ? t("yesterday") : formats.day.format(date);
  return hours ? `${name} ${time}` : name;
}

const timeElement = (seconds, hours) =>
  h("time", { datetime: dateOf(seconds).toISOString(), title: formats.full.format(dateOf(seconds)) }, when(seconds, hours));

const elements = (parts) =>
  parts.map((part) => {
    if (typeof part === "string") return part;
    if (part.code) return h("code", {}, elements(part.code));
    if (part.bold) return h("strong", {}, elements(part.bold));
    return h("a", { href: part.url, title: part.url, target: "_blank", rel: "noopener noreferrer" }, part.label ?? part.url);
  });

const blocks = (content) =>
  content.map((block) => {
    if (block.type === "code") return h("pre", { tabindex: "0" }, block.text);
    if (block.type === "text") return h("p", {}, elements(block.parts));
    return h(
      block.ordered ? "ol" : "ul",
      {},
      block.items.map((item) => h("li", { value: item.number }, blocks(item.blocks))),
    );
  });

const facts = (...pairs) => {
  const known = pairs.filter(([, value]) => value);
  return h("dl", {}, known.flatMap(([term, value]) => [h("dt", {}, term), h("dd", {}, value)]));
};

const agentFacts = (id) => {
  const agent = data.agents[id] ?? {};
  return [
    [t("machine"), agent.machine],
    [t("folder"), agent.folder],
    [t("task"), agent.task],
    [t("title"), agent.title],
    [t("since"), agent.since && when(agent.since, true)],
    [t("identifier"), id],
  ];
};

/** Return the address of the tab of a session, or null for the user and for a session that the bus forgot. */
const tabOf = (id) => data.agents[id] && address({ kind: "session", value: data.agents[id].session }, wide.matches ? place.open : null);
const textOf = (id) => names.get(id)?.text ?? id;
const clientOf = (id) => names.get(id)?.client ?? id;
const about = (ids) => ids.map((id) => [id, names.get(id), data.agents[id]?.session]); // to build again when a name changes

/** Say in which window the user answers: its folder, and its machine when the bus knows several. */
function answerIn(id) {
  const { folder, machine } = data.agents[id] ?? {};
  const machines = new Set(Object.values(data.agents).map((agent) => agent.machine));
  return [t("answerIn", { name: textOf(id) }), folder && t("folderOf", { folder }), machines.size > 1 && machine].filter(Boolean).join(", ");
}

// Tabs

const sameTab = (a, b) => a.kind === b.kind && a.value === b.value;
const keyOf = (tab) => `${tab.kind}:${tab.value}`;
const sessionName = (key) => {
  const id = Object.keys(data.agents).find((other) => data.agents[other].session === key);
  return id ? names.get(id).name : key;
};

function tabElement(tab, label, { unseen = 0, waiting = false } = {}) {
  const current = sameTab(tab, place.tab);
  const href = address(tab, wide.matches ? place.open : null);
  const mark = waiting ? t("approvalMark") : unseen > 0 && t("newMessages");
  const closable = tab.kind === "session";
  return keep(`tab ${keyOf(tab)}`, [label, current, href, mark], () =>
    h(
      "div",
      { class: `tab ${lineColor(tab.kind === "topic" ? tab.value : "")}` },
      h(
        "a",
        { href, "aria-current": current && "page" },
        h("span", {}, label),
        mark && h("i", { class: waiting ? "mark you" : "mark", title: mark, role: "img", "aria-label": mark }),
      ),
      closable && h("button", { type: "button", "aria-label": t("closeTab", { name: label }), onclick: closeSession }, "✕"),
    ),
  );
}

function closeSession() {
  followed = null;
  if (place.tab.kind === "session") location.hash = address({ kind: "all", value: "" }, wide.matches ? place.open : null);
  else render();
  $("tabs").querySelector("[aria-current]")?.focus();
}

function renderTabs() {
  const tabs = [tabElement({ kind: "all", value: "" }, t("everything"), data)];
  const topics = [...data.topics];
  // The topic of an old address may no longer be listed
  if (place.tab.kind === "topic" && !topics.some((topic) => topic.name === place.tab.value)) topics.push({ name: place.tab.value });
  tabs.push(...topics.map((topic) => tabElement({ kind: "topic", value: topic.name }, topic.name, topic)));
  if (followed !== null) tabs.push(tabElement({ kind: "session", value: followed }, sessionName(followed)));
  sync($("tabs"), tabs);
}

const showTab = () => $("tabs").querySelector("[aria-current]")?.parentElement.scrollIntoView({ block: "nearest", inline: "nearest" });

// Sessions

function stateText({ state, last_seen: seen }) {
  if (state === "working") return t("working");
  if (state === "watching") return t("watching");
  if (state === "offline") return t("offlineSince", { time: when(seen, true) });
  if (state === "client_open") return t("clientOpen", { time: when(seen, true) });
  if (state === "unreported") return t("unreported", { time: when(seen, true) });
  return t("idleSince", { time: when(seen, true) });
}

function sessionElement(session, where) {
  const { id, state, topics, last } = session;
  const agent = data.agents[id];
  const state_ = stateText(session);
  // Most sessions follow the topic of their folder: only say what is not expected
  const follows = topics.length === 0 ? t("noTopic") : topics.join() !== agent.folder && t("follows", { topics: topics.join(", ") });
  const time = last && when(last.at);
  const href = address({ kind: "session", value: agent.session });
  return keep(`session ${where} ${id}`, [session, agent, names.get(id), state_, time], () =>
    h(
      "a",
      { class: "session", href, title: id },
      h("i", { class: state === "working" ? "dot" : "dot idle" }),
      h("span", { class: "name" }, agent.task || agent.title || names.get(id).name),
      h("small", {}, [clientOf(id), agent.folder, state_, follows].filter(Boolean).join(" · ")),
      last && h("small", { class: "last" }, t("lastMessage", { title: plainText(last.title), time })),
    ),
  );
}

function renderSessions() {
  const order = (a, b) => (a.state === "working" ? 0 : 1) - (b.state === "working" ? 0 : 1) || textOf(a.id).localeCompare(textOf(b.id));
  const active = data.sessions.filter((session) => session.in_use).sort(order);
  const offline = data.sessions.filter((session) => !session.in_use).sort((a, b) => b.last_seen - a.last_seen);
  const working = active.filter((session) => session.state === "working");
  sync(
    $("at-work"),
    keep("at work", working.length, () => h("span", {}, h("i", { class: working.length ? "dot" : "dot idle" }), t("atWork", { n: working.length }))),
  );
  const content = active.map((session) => sessionElement(session, "menu"));
  if (offline.length) {
    const group = keep("offline", null, () => h("details", {}, h("summary"), h("div")));
    group.firstChild.textContent = t("offline", { n: offline.length });
    sync(group.lastChild, offline.map((session) => sessionElement(session, "menu")));
    content.push(group);
  }
  sync($("sessions"), content);
  return working;
}

// List of conversations

const isOpen = (key) => key === place.open;

function heroElement(entry, large) {
  const { key, title, agents, gone, question, at } = entry;
  const time = when(at);
  const alone = agents.length === 1 && !gone;
  const name = gone ? agents[0] : alone ? textOf(agents[0]) : listPeople(agents, names, data.agents, language);
  const text = question ? t("questionFrom", { name }) : gone ? t("goneSession", { name }) : alone ? answerIn(agents[0]) : t("severalAsk", { name });
  return keep(`row ${key}`, [entry, large, text, time, isOpen(key), keyOf(place.tab)], () =>
    h(
      "a",
      { class: large ? "hero large" : "hero", href: address(place.tab, key), "data-key": key, "aria-current": isOpen(key) },
      large && h("small", {}, t(question ? "question" : "approval")),
      timeElement(at),
      h("span", { class: "title" }, plainText(title)),
      h("span", { class: "who" }, text),
    ),
  );
}

/** Label a conversation that starts with a message to every session. */
const allLabel = ({ to }) => to === "all" && [h("span", { class: "all" }, t("toAll")), " "];

function rowElement(conversation) {
  const { id, to, title, last_subject: subject, topic, group, archived: old, unseen, at } = conversation;
  const key = `message/${id}`;
  const running = group === "running";
  const text = (running && progress(conversation, names, data.agents, t, language)) || who(conversation, names, data.agents, t, language);
  const { answered, missing } = stops(conversation, names, data.agents, t);
  const content = [title, subject, topic, to, group, old, unseen > 0, at, text, answered, missing.length, isOpen(key), keyOf(place.tab), when(at)];
  return keep(`row ${key}`, content, () => {
    const track = [...Array(Math.min(answered, 6)).fill(false), ...missing.map(() => true)];
    return h(
      "a",
      {
        class: `${running ? "run" : "row"} ${lineColor(topic)}${unseen ? " new" : ""}${to === "all" ? " wide" : ""}${old ? " archived" : ""}`,
        href: address(place.tab, key),
        "data-key": key,
        "aria-current": isOpen(key),
      },
      h("span", { class: "title" }, plainText(title), unseen > 0 && h("span", { class: "hidden" }, ` (${t("newMessages")})`)),
      timeElement(at),
      subject && h("span", { class: "who" }, t("nowAbout", { subject: plainText(subject) })),
      running &&
        missing.length > 0 &&
        h("span", { class: "track", "aria-hidden": "true" }, track.map((miss, i) => [i > 0 && h("b", { class: miss ? "gap" : "" }), h("i", { class: miss ? "miss" : "" })])),
      h("span", { class: "who" }, old && `${t("archived")} · `, allLabel(conversation), text),
    );
  });
}

const heading = (key, text) => keep(`heading ${key}`, text, () => h("h2", {}, text));

/** Say whose tab it is. */
function sessionHeader() {
  const session = data.sessions.find(({ id }) => data.agents[id].session === place.tab.value);
  if (!session) return null;
  const { id, topics } = session;
  const text = [clientOf(id), data.agents[id].folder, stateText(session)].filter(Boolean).join(" · ");
  const follows = topics.length ? t("follows", { topics: topics.join(", ") }) : t("noTopic");
  const choices = topicChoices(session, data.topics);
  return keep("session header", [id, text, follows, data.agents[id], choices], () =>
    h(
      "div",
      { class: "about" },
      h("p", {}, text),
      h("details", {}, h("summary", {}, t("details")), h("p", {}, follows), topicsElement(data.agents[id].session, choices), facts(...agentFacts(id))),
    ),
  );
}

/** Let the user place a session in a topic, remove it, or leave the choice to its agent. */
function topicsElement(key, choices) {
  if (choices.length === 0) return null;
  const options = (follows) => [["agent", t(follows ? "topicAgentIn" : "topicAgentOut")], ["member", t("topicPlaced")], ["left", t("topicRemoved")]];
  return h(
    "fieldset",
    { class: "topics" },
    h("legend", {}, t("topicsChoice")),
    h("p", {}, t("topicsChoiceHelp")),
    choices.map(({ name, choice, follows }) =>
      h(
        "label",
        { class: lineColor(name) },
        h("span", {}, t("topicName", { name })),
        h("select", { onchange: (event) => chooseTopic(event, key, name) }, options(follows).map(([value, text]) => h("option", { value, selected: value === choice }, text))),
      ),
    ),
  );
}

/** Apply the choice of the user: the agent is told at its next turn, without being woken. */
async function chooseTopic(event, session, topic) {
  const select = event.target;
  select.disabled = true;
  const done = await attempt(() => call("/web/topic", { session, topic, choice: select.value }));
  select.disabled = false;
  if (!done) select.value = topicChoices(data.sessions.find(({ id }) => data.agents[id].session === session), data.topics).find(({ name }) => name === topic).choice;
  poll();
}

/** Choose between what the session of this tab sent, what it received, and both. */
function partChoice() {
  const choose = (value) => () => {
    part = value;
    limit = FINISHED;
    list.scrollTop = 0;
    ask();
  };
  const parts = [["session", t("partAll")], ["sent", t("partSent")], ["received", t("partReceived")]];
  return keep("parts", part, () =>
    h(
      "div",
      { class: "parts", role: "group", "aria-label": t("partLabel") },
      parts.map(([value, label]) => h("button", { type: "button", "aria-pressed": String(value === part), onclick: choose(value) }, label)),
    ),
  );
}

/** Title the recent conversations, with the control that hides or shows the archived ones. */
function recentHeading() {
  const toggle = () => {
    archived = !archived;
    localStorage.setItem("archived", archived ? "shown" : "hidden");
    ask();
  };
  return keep("heading recent", [archived, data.archived], () =>
    h(
      "div",
      { class: "heading" },
      h("h2", {}, t("recent")),
      data.archived > 0 && h("button", { type: "button", class: "quiet", onclick: toggle }, t(archived ? "hideArchived" : "showArchived", { n: data.archived })),
    ),
  );
}

function renderList() {
  const awaited = approvalEntries(data, place.tab);
  const groups = { running: [], recent: [] };
  for (const conversation of data.conversations) groups[conversation.group]?.push(conversation);
  const content = [];
  if (place.tab.kind === "session") content.push(sessionHeader(), partChoice());
  if (awaited.length > 1) {
    content.push(heading("approvals", t(awaited.some((entry) => entry.question) ? "awaitedCount" : "approvalCount", { n: awaited.length })));
  }
  content.push(...awaited.map((entry, index) => heroElement(entry, index === 0)));
  if (!awaited.length && place.tab.kind !== "session") content.push(keep("calm", null, () => h("p", { class: "calm" }, t("noApproval"))));
  if (data.conversations.some((conversation) => conversation.unseen) || unseenHere()) {
    content.push(keep("mark seen", null, () => h("button", { type: "button", class: "quiet", onclick: markTabSeen }, t("markSeen"))));
  }
  if (groups.running.length) content.push(heading("running", t("running")), groups.running.map(rowElement));
  if (groups.recent.length || data.archived) {
    const recent = keep("recent", null, () => h("div", { class: "rows" }));
    sync(recent, groups.recent.map(rowElement));
    content.push(recentHeading(), recent);
  }
  if (data.more) content.push(keep("more", null, () => h("button", { type: "button", class: "quiet", onclick: showOlder }, t("showOlder"))));
  if (!data.conversations.length && !awaited.length && !data.archived) {
    const text = t(place.tab.kind === "all" ? "emptyAll" : "emptyTab");
    content.push(keep("empty", text, () => h("p", { class: "about" }, text)));
  }
  sync($("rows"), content);
}

function unseenHere() {
  if (place.tab.kind === "all") return data.unseen > 0;
  return place.tab.kind === "topic" && data.topics.some((topic) => topic.name === place.tab.value && topic.unseen > 0);
}

// Open conversation

const FACES = { Codex: "Cx", Copilot: "Co", "Copilot (VS Code)": "Co" };
const face = (client, kind = "") => h("span", { class: `face ${kind}`, "aria-hidden": "true" }, FACES[client] ?? client[0].toUpperCase());

/** Say where the user answers, and offer to hide what is settled. `body` says what to hide. */
function approvalBox(id, body, gone = false) {
  const where = gone ? "" : answerIn(id);
  const hide = async (event) => {
    event.target.disabled = true;
    await attempt(() => call("/web/hide", body));
    event.target.disabled = false;
    if (data) poll(); // unless the user signed out meanwhile
  };
  return keep(`approval ${JSON.stringify(body)}`, [id, names.get(id), where, gone], () =>
    h(
      "div",
      { class: "ask" },
      h("p", { class: "asks" }, gone ? t("goneSession", { name: id }) : t("asks", { name: clientOf(id) })),
      !gone && h("p", {}, `${where}.`),
      h("p", {}, t("givenThere")),
      h("button", { type: "button", title: t("hideHelp"), onclick: hide }, t("hide")),
    ),
  );
}

/** Say to whom a message goes when it is not obvious: to a group, or to one of several people. */
function recipient(message, people, crowd) {
  if (message.to === "all") return t("everyone");
  if (isGroup(message.to)) return t("group", { topic: message.to.slice(1) });
  const { client, detail } = people.get(message.to) ?? { client: message.to, detail: "" };
  return crowd && t("toPerson", { name: detail ? `${client} (${detail})` : client });
}

function messageElement(message, { subject, people, crowd, next, beside, links, resend, settle, remind, reminder }) {
  const { client } = people.get(message.from);
  const target = recipient(message, people, crowd);
  const short = firstLines(message.body);
  const whole = short === null || expanded.has(message.id);
  const toggle = () => {
    if (!expanded.delete(message.id)) expanded.add(message.id);
    render();
  };
  return h(
    "article",
    { class: `msg ${next}`, "data-id": message.id },
    face(client, message.from === USER && "me"),
    h(
      "div",
      { class: "body" },
      h(
        "div",
        { class: "by" },
        // The name of a session leads to its tab
        h(links.from ? "a" : "span", { class: "author", href: links.from, title: message.from }, h("strong", {}, client), beside && h("span", {}, beside)),
        target && h(links.to ? "a" : "span", { href: links.to }, target),
        timeElement(message.created_at, true),
      ),
      subject && h("h3", {}, elements(inline(message.subject))),
      h("div", { class: "text" }, blocks(format(whole ? message.body : short))),
      short !== null && h("button", { type: "button", "aria-expanded": String(whole), onclick: toggle }, t(whole ? "showLess" : "showMore")),
      message.undelivered && h("p", { class: "unread" }, t("notRead"), resend && h("button", { type: "button", onclick: resend }, t("sendAgain"))),
      message.status.state === "nobody" && !message.undelivered && h("p", { class: "unread" }, t("nobody")),
      message.absent?.length > 0 && absentElement(message.absent),
      settle &&
        h(
          "p",
          { class: "unread" },
          h("button", { type: "button", title: t("settleHelp"), onclick: settle }, t("settle")),
          remind && h("button", { type: "button", title: t("remindHelp"), "aria-expanded": String(Boolean(reminder)), onclick: remind }, t("remind")),
        ),
      reminder && reminderElement(message.id, reminder),
    ),
  );
}

/** List the absent sessions that did not receive a request to a group. */
function absentElement(absent) {
  const line = ({ agent, repo, task, last_seen }) => {
    const name = textOf(agent);
    const details = [repo && t("folderOf", { folder: repo }), !name.includes(task) && task, t("lastActivity", { time: when(last_seen, true) })];
    return [name, ...details].filter(Boolean).join(", ");
  };
  return h("div", { class: "absent" }, h("p", {}, t("absent", { n: absent.length })), h("ul", {}, absent.map((session) => h("li", {}, line(session)))));
}

function missingElement(key, text, client, last, kind = "") {
  return keep(`missing ${key}`, [text, client, last, kind], () =>
    h("div", { class: `msg miss ${last ? "last" : "before"}` }, client ? face(client, kind) : h("span", { class: "face", "aria-hidden": "true" }, "?"), h("p", {}, text)),
  );
}

/** Give the identifiers, and who read what. */
function detailsElement({ id, messages, people }) {
  const readers = [...new Set(messages.flatMap((m) => m.status.recipients.map((r) => r.agent_id)))];
  const readings = messages.map((m) => [m.id, m.expects_reply, m.status.state, m.status.recipients]);
  return keep(`details ${id}`, [readings, people, about([...people, ...readers]), people.map((other) => data.agents[other])], () => {
    const reading = (r) => t(r.reading, { name: textOf(r.agent_id) });
    return h(
      "details",
      { class: "more" },
      h("summary", {}, t("details")),
      people.filter((other) => other !== USER).map((other) => [h("h3", {}, textOf(other)), facts(...agentFacts(other))]),
      messages.map((message) => [
        h("h3", {}, t("readingOf", { name: textOf(message.from), time: when(message.created_at, true) })),
        h("ul", {}, message.status.recipients.length ? message.status.recipients.map((r) => h("li", {}, reading(r))) : h("li", {}, t("nobodyGot"))),
      ]),
    );
  });
}

const backLink = () =>
  keep("back", address(place.tab), () => h("a", { class: "back", href: address(place.tab) }, `← ${t("back")}`));

/** Build the title of what is open. It takes the focus, so that a keyboard or a screen reader continues from there. */
const titleElement = (text) => keep("title", text, () => h("h2", { id: "subject", tabindex: "-1" }, elements(inline(text))));

function conversationContent(conversation) {
  const { to, title, topic, messages, archived: old } = conversation;
  const state = [topic, progress(conversation, names, data.agents, t, language)].filter(Boolean).join(" · ");
  const content = [backLink(), titleElement(title)];
  if (state || to === "all") {
    content.push(keep("state", [state, topic, to], () => h("p", { class: `state ${lineColor(topic)}` }, allLabel(conversation), state)));
  }
  if (old) content.push(keep("archived", null, () => h("p", { class: "about" }, h("strong", {}, t("archived")), ` · ${t("archivedHelp")}`)));
  if (!messages) return [...content, keep("loading", null, () => h("p", { class: "about" }, t("loading")))];

  content.push(...conversation.approvals.map((approval) => approvalBox(approval.agent, { reply: approval.reply })));
  const everyone = [...new Set([...conversation.people, ...messages.flatMap((m) => [m.from, ...(isGroup(m.to) ? [] : [m.to])])])];
  const people = peopleNames(everyone, names, data.agents);
  const crowd = new Set(everyone.map((id) => data.agents[id]?.session ?? id)).size > 2;
  const { missing } = stops(conversation, names, data.agents, t);
  const ends = [
    ...conversation.approvals.slice(0, 1).map(() => ({ key: "you", text: t("yourApproval"), client: "?", kind: "you" })),
    ...missing.map(({ agent, text }) => {
      if (agent === USER) return { key: "reply", text, client: "?", kind: "you" };
      return { key: agent ?? "anyone", text, client: agent && clientOf(agent) };
    }),
  ];
  let subject = title;
  const line = keep(`line ${conversation.id}`, topic, () => h("div", { class: lineColor(topic) }));
  sync(
    line,
    messages.map((message, index) => {
      const changes = subjectChange(subject, message.subject);
      if (message.subject) subject = message.subject;
      const next = index < messages.length - 1 ? "" : ends.length ? "before" : "last";
      const { seen, status, ...written } = message;
      const beside = besideClient(message.from, people, names, data.agents);
      const links = { from: tabOf(message.from), to: tabOf(message.to) };
      const again = resendTo(message, messages, data);
      const context = [changes, next, crowd, people.get(message.from), people.get(message.to), beside, links, again, expanded.has(message.id), when(message.created_at, true)];
      const resend = again && (() => sendAgain(conversation.id, message, again));
      const open = message.settleable;
      const settle = open && ((event) => settleQuestion(event, message.id));
      const remind = open && !message.undelivered && (() => (reminders.has(message.id) ? closeReminder(message.id) : openReminder(message.id)));
      if (!remind) reminders.delete(message.id); // settled or no longer delivered meanwhile
      const reminder = reminders.get(message.id);
      const absent = (message.absent ?? []).map(({ agent }) => [agent, textOf(agent)]);
      return keep(`message ${message.id}`, [written, context, open, absent, reminder ?? null], () =>
        messageElement(message, { subject: changes, people, crowd, next, beside, links, resend, settle, remind, reminder }),
      );
    }),
    ends.map(({ key, text, client, kind }, index) => missingElement(key, text, client, index === ends.length - 1, kind)),
  );
  content.push(line);
  if (conversation.pending.length && !conversation.approvals.length) {
    const close = async (event) => {
      event.target.disabled = true;
      await attempt(() => call("/web/close", { conversation: conversation.id }));
      event.target.disabled = false;
      if (data) poll();
    };
    content.push(keep(`stop ${conversation.id}`, null, () => h("button", { type: "button", class: "quiet stop", onclick: close }, t("stopWaiting"))));
  }
  content.push(replyForm(conversation), detailsElement({ ...conversation, people: everyone }));
  return content;
}

// Writing

const option = (value, text) => h("option", { value }, text);
const groupName = (to) => (to === "all" ? t("everySession") : t("topicName", { name: to.slice(1) }));

function replyForm(conversation) {
  const { choices, proposed } = replyChoices(conversation, data);
  if (!choices.length) return null; // the bus no longer knows anyone here
  return writeForm(`message/${conversation.id}`, {
    label: t("yourReply"),
    choices,
    proposed,
    options: () => choices.map((to) => option(to, isGroup(to) ? groupName(to) : textOf(to))),
    follows: (to) => replyTarget(conversation, to, data),
    warns: conversation.approvals.length + conversation.questions.length > 0,
  });
}

function newContent() {
  const proposed = recipientOf(place.tab, data);
  const groups = ["all", ...data.topics.map((topic) => `#${topic.name}`)];
  const sessions = data.sessions
    .filter((session) => session.reachable || session.id === proposed)
    .map((session) => session.id)
    .sort((a, b) => textOf(a).localeCompare(textOf(b)));
  return [
    backLink(),
    titleElement(t("writeTitle")),
    writeForm("new", {
      label: t("yourMessage"),
      choices: [...groups, ...sessions],
      proposed,
      options: () => [
        h("option", { value: "", disabled: true }, t("chooseRecipient")),
        h("optgroup", { label: t("sessions") }, sessions.map((id) => option(id, textOf(id)))),
        h("optgroup", { label: t("topics") }, groups.slice(1).map((to) => option(to, groupName(to)))),
        option("all", groupName("all")),
      ],
      follows: () => ({ message: null, answers: false }),
      warns: false,
    }),
  ];
}

/**
 * Build the box where the user writes. What they typed and chose lives in `drafts`: it survives the updates of the page,
 * and is still there when they come back.
 */
function writeForm(key, { label, choices, proposed, options, follows, warns }) {
  if (!drafts.has(key)) drafts.set(key, { text: "", to: null, expects: null, wake: false, error: "", sending: false });
  const draft = drafts.get(key);
  const to = choices.includes(draft.to) ? draft.to : proposed;
  const { message, answers } = to ? follows(to) : {};
  const group = to !== "" && isGroup(to);
  const expectations = group ? ["one", "everyone", ""] : ["one", ""];
  const expects = expectations.includes(draft.expects) ? draft.expects : answers ? "" : "one";
  const known = to ? announcement(to, message ?? null) : null;
  const { text, wake, background, woken, kept } = announced(known?.answer ?? null, to, data, t);
  const told = known?.error ? t(`error_${known.error}`) : text;

  const change = (name) => (event) => {
    draft[name] = event.target.type === "checkbox" ? event.target.checked : event.target.value;
    if (name === "to") draft.wake = false; // chosen for someone else
    render();
  };
  const form = keep(`write ${key}`, null, () => h("form", { class: "write" }, ["to", "text", "how", "end"].map((name) => h("div", { class: name }))));
  form.onsubmit = (event) => {
    event.preventDefault();
    const keys = (known?.answer?.recipients ?? []).filter((r) => r.wake).map((r) => r.key);
    if (to) send(key, draft, { to, body: draft.text, expects_reply: expects, reply_to: message ?? null, wake: wake !== "" && draft.wake ? keys : [] });
  };
  const [recipients, writing, how, end] = form.children;

  const select = (name, title, value, content, build) => {
    const element = keep(`write ${key} ${name}`, content, () => h("label", {}, h("span", {}, title), h("select", { required: true, onchange: change(name) }, build())));
    element.lastChild.value = value;
    return element;
  };
  const alone = choices.length === 1;
  sync(recipients, alone ? keep(`write ${key} only`, textOf(to), () => h("p", {}, `${t("writeTo")} ${isGroup(to) ? groupName(to) : textOf(to)}`)) : select("to", t("writeTo"), to, about(choices), options));

  const area = keep(`write ${key} text`, null, () => {
    const typed = (event) => (draft.text = event.target.value);
    const shortcut = (event) => {
      if (event.key === "Enter" && (event.ctrlKey || event.metaKey) && !event.isComposing) form.requestSubmit();
    };
    return h("textarea", { rows: 3, required: true, "aria-label": label, placeholder: label, oninput: typed, onkeydown: shortcut });
  });
  if (area.value !== draft.text) area.value = draft.text;
  area.readOnly = draft.sending; // what is typed meanwhile would be lost
  sync(writing, area);

  const expectText = { one: t(group ? "expectOneOf" : "expectOne"), everyone: t("expectEveryone"), "": t("expectNone") };
  sync(
    how,
    select("expects", t("expects"), expects, expectations, () => expectations.map((value) => option(value, expectText[value]))),
    told && keep(`write ${key} delivery`, told, () => h("p", {}, told)),
    wake &&
      keep(`write ${key} wake`, [wake, draft.wake], () =>
        h("label", { class: "check" }, h("input", { type: "checkbox", checked: draft.wake, onchange: change("wake") }), wake),
      ),
    wake && draft.wake && keep(`write ${key} woken`, [woken, kept], () => wokenElement(woken, kept)),
    background && draft.wake && keep(`write ${key} wake help`, null, () => h("p", {}, t("wakeHelp"))),
    warns && keep(`write ${key} warning`, null, () => h("p", {}, t("notApproval"))),
  );
  const button = keep(`write ${key} send`, null, () => h("button", { title: t("sendHelp") }, t("send")));
  button.disabled = draft.sending;
  sync(end, button, draft.error && keep(`write ${key} error`, draft.error, () => h("p", { class: "error", role: "alert" }, draft.error)));
  return form;
}

/** Name the sessions that a wake-up reaches, and the others with the reason. */
function wokenElement(woken, kept) {
  return h(
    "div",
    { class: "woken" },
    woken.length > 0 && h("p", {}, t("willWake", { names: woken.map(textOf).join(", ") })),
    kept.length > 0 && [h("p", {}, t("wontWake")), h("ul", {}, kept.map(({ agent, reason }) => h("li", {}, t("namedReason", { name: textOf(agent), reason }))))],
  );
}

const announcements = new Map(); // "to reply_to" -> { answer, error, asked, loading }: what the server announces
const ANNOUNCED_MS = 5000; // a session may change state meanwhile: ask again

/** Return what the server last announced for a message to `to`, and ask it again when it is old. */
function announcement(to, replyTo) {
  const key = `${to} ${replyTo ?? ""}`;
  const known = announcements.get(key);
  if (known && (known.loading || Date.now() - known.asked < ANNOUNCED_MS)) return known;
  const entry = { answer: known?.answer ?? null, error: "", asked: Date.now(), loading: true };
  announcements.set(key, entry);
  const query = new URLSearchParams(replyTo === null ? { to } : { to, reply_to: String(replyTo) });
  call(`/web/recipients?${query}`)
    .then(
      ({ content }) => Object.assign(entry, { answer: content }),
      (error) => {
        // An old answer must not choose whom to wake
        Object.assign(entry, { answer: null, error: error instanceof Refusal ? error.message : "unreachable" });
        if (entry.error === "signed_out") signedOut("signed_out");
      },
    )
    .finally(() => {
      entry.loading = false;
      if (data) render();
    });
  return entry;
}

const reminders = new Map(); // message id -> { answer, error, wake, sending, done }: the box that reminds a question

/** Ask the server whom a reminder of a question concerns, then show it below the question. */
async function openReminder(message) {
  const state = { answer: null, error: "", wake: false, sending: false, done: null };
  reminders.set(message, state);
  render();
  try {
    state.answer = (await call(`/web/recipients?remind=${message}`)).content;
  } catch (error) {
    if (!(error instanceof Refusal)) throw error;
    if (error.message === "signed_out") return signedOut("signed_out");
    state.error = error.message;
  }
  render();
}

async function sendReminder(message) {
  const state = reminders.get(message);
  if (!state || state.sending) return;
  const all = state.answer.recipients;
  state.sending = true;
  render();
  try {
    const wake = state.wake ? all.filter((r) => r.wake).map((r) => r.key) : [];
    state.done = (await call("/web/remind", { message, sessions: all.map((r) => r.key), wake })).content.reminded;
    setTimeout(() => reminders.get(message) === state && closeReminder(message), 6000);
    if (data) poll();
  } catch (error) {
    if (!(error instanceof Refusal)) throw error;
    if (error.message === "signed_out") return signedOut("signed_out");
    state.error = error.message;
  } finally {
    state.sending = false;
    render();
  }
}

function closeReminder(message) {
  reminders.delete(message);
  render();
}

/** The box that reminds a question: who, whether to wake them, and who a wake-up cannot reach. */
function reminderElement(message, state) {
  const cancel = h("button", { type: "button", onclick: () => closeReminder(message) }, t("cancel"));
  if (state.error) return h("div", { class: "remind" }, h("p", { class: "error", role: "alert" }, t(`error_${state.error}`)), cancel);
  if (state.done !== null) {
    const text = state.done ? t("reminded", { n: state.done }) : t("remindedNone");
    return h("div", { class: "remind" }, h("p", { role: "status" }, text));
  }
  if (!state.answer) return h("div", { class: "remind" });
  const all = state.answer.recipients;
  if (!all.length) return h("div", { class: "remind" }, h("p", {}, t("remindNobody")), cancel);
  const wakeable = all.filter((r) => r.wake);
  const kept = all.filter((r) => !r.wake).map(({ agent, reason }) => ({ agent, reason: t(`reason_${reason}`) }));
  const submit = (event) => {
    event.preventDefault();
    sendReminder(message);
  };
  const toggle = (event) => {
    state.wake = event.target.checked;
    render();
  };
  return h(
    "form",
    { class: "remind", onsubmit: submit },
    h("p", {}, t("remindWho", { n: all.length, names: all.map((r) => textOf(r.agent)).join(", ") })),
    wakeable.length > 0 && h("label", { class: "check" }, h("input", { type: "checkbox", checked: state.wake, onchange: toggle }), t("wakeGroup", { n: wakeable.length })),
    state.wake && [wokenElement(wakeable.map((r) => r.agent), kept), kept.length > 0 && h("p", {}, t("remindNextTurn"))],
    h("div", {}, h("button", { disabled: state.sending }, t("remindSend")), cancel),
  );
}

/** Mark a question of the user as settled: it stops waiting for replies. */
async function settleQuestion(event, message) {
  event.target.disabled = true;
  await attempt(() => call("/web/settle", { message }));
  event.target.disabled = false;
  if (data) poll();
}

/** Put a message that nobody read in the box to reply: the user sees when it will be read before they send it. */
function sendAgain(conversation, message, to) {
  const key = `message/${conversation}`;
  const draft = drafts.get(key);
  const text = [draft.text.trim(), message.body].filter(Boolean).join("\n\n");
  Object.assign(draft, { text, to, expects: message.expects_reply, wake: false });
  render();
  const area = talk.querySelector(".write textarea");
  area.scrollIntoView({ block: "center" });
  area.focus({ preventScroll: true });
}

async function send(key, draft, message) {
  if (draft.sending) return;
  Object.assign(draft, { sending: true, error: "" });
  render();
  try {
    const { content } = await call("/web/send", message);
    Object.assign(draft, { text: "", to: null, expects: null, wake: false });
    if (key === "new" && place.open === "new") location.hash = address(place.tab, `message/${content.id}`);
    else if (data) poll();
  } catch (error) {
    if (!(error instanceof Refusal)) throw error;
    if (error.message === "signed_out") return signedOut("signed_out");
    draft.error = t(`error_${error.message}`);
  } finally {
    draft.sending = false;
    render();
  }
}

function waitContent(id) {
  const wait = data.awaited.waits.find((other) => other.id === id);
  if (!wait) return [backLink(), keep("settled", null, () => h("p", { class: "about" }, t("settled")))];
  const links = wait.conversations.map((c) => ({ href: address(place.tab, `message/${c.id}`), title: plainText(c.title), time: when(c.at) }));
  return [
    backLink(),
    titleElement(wait.question),
    approvalBox(wait.agent, { wait: wait.id }, wait.gone),
    links.length > 0 &&
      keep("its conversations", links, () =>
        h("div", { class: "its" }, h("h3", {}, t("itsConversations")), links.map(({ href, title, time }) => h("a", { href }, h("span", {}, title), h("small", {}, time)))),
      ),
    !wait.gone && keep("wait details", [agentFacts(wait.agent)], () => h("details", { class: "more" }, h("summary", {}, t("details")), facts(...agentFacts(wait.agent)))),
  ];
}

function restContent(working) {
  const text = working.length ? t("sessionsAtWork") : t("nobodyAtWork");
  return [
    keep("rest title", text, () => h("h2", {}, text)),
    keep("choose", null, () => h("p", { class: "state" }, t("choose"))),
    ...working.map((session) => sessionElement(session, "pane")),
  ];
}

const openNumber = () => (place.open?.startsWith("message/") ? Number(place.open.slice(8)) : null);

/** Return the open conversation: whole, or only what the list knows while its messages are on their way. */
function openConversation() {
  const number = openNumber();
  if (data.open?.messages.some((message) => message.id === number)) return data.open;
  if (shown?.open === place.open) return null;
  return data.conversations.find((conversation) => conversation.id === number) ?? { id: number, title: t("loading"), topic: "", pending: [], approvals: [], questions: [], people: [] };
}

function renderTalk(working) {
  const number = openNumber();
  let content;
  if (!place.open) content = restContent(working);
  else if (place.open === "new") content = newContent();
  else if (number === null) content = waitContent(Number(place.open.slice(5)));
  else {
    const conversation = openConversation();
    content = conversation ? conversationContent(conversation) : [backLink(), keep("gone", null, () => h("p", { class: "about" }, t("missingConversation")))];
  }
  document.body.classList.toggle("reading", place.open !== null);
  sync($("pane"), content);
}

// Everything, without moving what the user reads

function render() {
  if (!data) return;
  day = new Date().toDateString();
  names = sessionNames(data.agents, { when: (time) => t("firstSeen", { time: when(time, true) }) });
  names.set(USER, { client: t("you"), name: "", text: t("you") });
  const top = list.getBoundingClientRect().top;
  // At the top, what is new pushes the rest down; lower, the entries being read stay where they are
  const anchor = list.scrollTop > 0 && [...list.querySelectorAll("[data-key]")].find((row) => row.getBoundingClientRect().bottom > top);
  const offset = anchor && anchor.getBoundingClientRect().top;

  const approvals = sessionsAwaiting(decisionsAwaited(data.awaited), data.agents);
  document.title = `${approvals ? `(${approvals}) ` : ""}agent-bus`;
  $("write").href = address(place.tab, "new");
  renderTabs();
  const working = renderSessions();
  renderList();
  renderTalk(working);
  forgetUnused();

  if (anchor) {
    const same = anchor.isConnected ? anchor : list.querySelector(`[data-key="${CSS.escape(anchor.dataset.key)}"]`);
    if (same) list.scrollTop += same.getBoundingClientRect().top - offset;
  }
}

/** Show a button that goes to what arrived out of sight, until the user gets there. */
function pill(id, scroller, text, go, reached) {
  const button = h("button", { type: "button", onclick: go }, text);
  const check = () => {
    if (!reached()) return;
    scroller.removeEventListener("scroll", check);
    button.remove();
  };
  $(id).replaceChildren(button);
  scroller.addEventListener("scroll", check, { passive: true });
  check();
}

const clearPill = (id) => $(id).replaceChildren();

function announce(before) {
  const latest = (state) => Math.max(0, ...state.conversations.filter((c) => c.unseen).map((c) => c.at));
  if (latest(data) > latest(before) && list.scrollTop > 0) {
    pill("above", list, `↑ ${t("newAbove")}`, () => list.scrollTo({ top: 0 }), () => list.scrollTop === 0);
  }
  if (!data.open || data.open.id !== before.open?.id) return;
  const known = new Set(before.open.messages.map((message) => message.id));
  const fresh = data.open.messages.find((message) => !known.has(message.id));
  if (!fresh) return;
  const find = () => talk.querySelector(`[data-id="${fresh.id}"]`);
  const reached = () => !find() || find().getBoundingClientRect().top < talk.getBoundingClientRect().bottom - 40;
  pill("below", talk, `↓ ${t("newBelow")}`, () => find()?.scrollIntoView({ block: "start" }), reached);
}

/** Place the conversation that was just opened: at its first new message when the beginning was already read. */
function startReading(focus) {
  clearPill("below");
  const first = data.open?.messages.findIndex((message) => !message.seen) ?? -1;
  const target = first > 0 && !data.open.approvals.length && talk.querySelector(`[data-id="${data.open.messages[first].id}"]`);
  talk.scrollTop = 0;
  if (target) target.scrollIntoView({ block: "start" });
  // After the list gave the focus back to the entry that was just selected, see `restore`
  if (focus) queueMicrotask(() => (place.open === "new" ? talk.querySelector("select") : $("subject"))?.focus({ preventScroll: true }));
}

// What the user has seen

async function reportSeen() {
  if (document.visibilityState !== "visible" || !data?.open || openConversation() !== data.open) return;
  const { id, messages } = data.open;
  const last = messages.at(-1).id;
  if (messages.every((message) => message.seen) || reported.get(id) === last) return;
  reported.set(id, last);
  if (await attempt(() => call("/web/seen", { view: `conversation:${id}`, last }))) poll();
  else reported.delete(id);
}

async function markTabSeen() {
  if (await attempt(() => call("/web/seen", { view: viewName(), last: data.last, archived }))) poll();
}

// Talking to the bus

/** The bus refused, or did not answer: the message is a code of texts.js. Other errors are bugs, left to the console. */
class Refusal extends Error {}

async function call(path, body, options = {}) {
  const init = { cache: "no-store", signal: AbortSignal.timeout(10000), ...options };
  if (body) Object.assign(init, { method: "POST", body: JSON.stringify(body), headers: { "Content-Type": "application/json" } });
  let response;
  try {
    response = await fetch(path, init);
  } catch {
    throw new Refusal("unreachable");
  }
  if (response.status === 304) return null;
  let content;
  try {
    content = await response.json();
  } catch {
    throw new Refusal("unreachable"); // cut short, or sent by something between the page and the bus
  }
  if (!response.ok) throw new Refusal(content.error);
  return { content, etag: response.headers.get("ETag") ?? "" };
}

/** Run an action that the bus can refuse, and tell whether it worked. */
async function attempt(action) {
  try {
    await action();
    return true;
  } catch (error) {
    if (!(error instanceof Refusal)) throw error;
    if (error.message === "unreachable") setLost(true);
    return false;
  }
}

const viewName = () => (place.tab.kind === "all" ? "all" : `${place.tab.kind === "session" ? part : place.tab.kind}:${place.tab.value}`);

function schedule(delay) {
  clearTimeout(timer);
  timer = setTimeout(poll, delay ?? (document.visibilityState === "visible" ? VISIBLE_DELAY : HIDDEN_DELAY));
}

async function poll() {
  clearTimeout(timer);
  request?.abort();
  const current = (request = new AbortController());
  const asked = place;
  const timeout = setTimeout(() => current.abort(), 10000);
  try {
    const open = openNumber();
    const query = `view=${encodeURIComponent(viewName())}&limit=${limit}&archived=${Number(archived)}${open === null ? "" : `&open=${open}`}`;
    const response = await call(`/web/state?${query}`, null, { signal: current.signal, headers: etag ? { "If-None-Match": etag } : {} });
    if (current !== request) return;
    setLost(false);
    if (response) {
      etag = response.etag;
      receive(response.content, asked);
    } else if (day !== new Date().toDateString()) {
      render(); // "14:05" becomes "yesterday"
    }
  } catch (error) {
    if (!(error instanceof Refusal)) throw error;
    if (current !== request) return;
    if (error.message === "signed_out") return signedOut(data ? "signed_out" : "");
    if (error.message === "unknown_topic") return void (location.hash = address({ kind: "all", value: "" }, place.open));
    setLost(true);
  } finally {
    clearTimeout(timeout);
    if (current === request && !$("app").hidden) schedule();
  }
}

function receive(next, asked) {
  const before = data;
  const moved = !shown || !sameTab(shown.tab, asked.tab);
  const opened = !shown || shown.open !== asked.open;
  data = next;
  shown = asked;
  $("app").hidden = false;
  $("sign-in").hidden = true;
  if (!before && wide.matches && !place.open) {
    const [first] = approvalEntries(data, place.tab);
    if (first) {
      // Only what waits for the user opens by itself: opening a conversation marks it as seen
      history.replaceState(null, "", address(place.tab, first.key));
      place = readAddress(location.hash);
      etag = ""; // the same answer would not be sent again
      render();
      return void queueMicrotask(poll);
    }
  }
  if (moved) list.scrollTop = 0;
  render();
  if (moved) {
    clearPill("above");
    showTab();
  }
  if (opened) startReading(false);
  if (before && !moved && !chosen) announce(before);
  chosen = false;
  reportSeen();
  notifyApprovals();
}

/** Ask for another list at once, after the user chose what it shows. */
function ask() {
  chosen = true;
  etag = "";
  render();
  poll();
}

function showOlder() {
  limit += FINISHED;
  ask();
}

function setLost(lost) {
  if (!lost) lostSince = null;
  else lostSince ??= new Date();
  if (lost && !data) return showSignIn(t("error_unreachable"));
  $("lost").hidden = !lost;
  if (lost) $("lost").textContent = t("lost", { time: formats.time.format(lostSince) });
}

// Signing in and out

function showSignIn(error = "") {
  $("app").hidden = true;
  const section = $("sign-in");
  section.hidden = false;
  section.replaceChildren(
    h("h1", {}, t("signInTitle")),
    ...(error ? [h("p", { class: "error", role: "alert" }, error)] : []),
    h("p", {}, t("signInHow")),
    h("code", {}, "agent-bus-open"),
    h("p", {}, t("signInPhone")),
    h("code", {}, "agent-bus-open --print --url https://…"),
  );
  document.title = "agent-bus";
  if (lostSince) schedule();
}

function signedOut(reason) {
  clearTimeout(timer);
  request?.abort();
  request = null;
  data = null;
  shown = null;
  followed = null;
  awaited = null;
  lostSince = null;
  etag = "";
  for (const kept of [expanded, reported, drafts]) kept.clear();
  for (const id of ["tabs", "sessions", "rows", "pane", "above", "below"]) $(id).replaceChildren();
  forgetUnused();
  showSignIn(reason && t(`error_${reason}`));
}

async function start() {
  if (location.pathname === "/login") {
    const code = location.hash.slice(1);
    history.replaceState(null, "", "/"); // the code must not stay in the address bar
    place = readAddress(location.hash);
    if (code) {
      try {
        await call("/web/login", { code });
      } catch (error) {
        if (!(error instanceof Refusal)) throw error;
        return showSignIn(t(`error_${error.message}`));
      }
    }
  }
  poll();
}

// Notifications

const wantsNotifications = () => localStorage.getItem("notify") === "on" && "Notification" in window && Notification.permission === "granted";

function notifyApprovals() {
  const noticed = worthNotice(data.awaited);
  const found = newDecisions(awaited, noticed);
  awaited ??= new Set();
  noticed.forEach((notice) => awaited.add(notice.key));
  if (!wantsNotifications() || (document.visibilityState === "visible" && document.hasFocus())) return;
  for (const decision of found) {
    const name = decision.gone ? decision.agent : textOf(decision.agent);
    notify(t(decision.written ? "notifyMessage" : "notifyTitle", { name }), `approval-${decision.key}`, () => {
      location.hash = address({ kind: "all", value: "" }, decision.target);
    });
  }
}

function notify(title, tag, onclick) {
  try {
    const notification = new Notification(title, { tag, icon: "/static/icon.svg" });
    notification.onclick = () => {
      window.focus();
      notification.close();
      onclick?.();
    };
    return true;
  } catch {
    return false; // Chrome on Android only notifies from a service worker
  }
}

function renderNotify(note = "") {
  $("notify").textContent = wantsNotifications() ? t("notifyOff") : t("notifyOn");
  $("notify-note").textContent = note;
}

$("notify").addEventListener("click", async () => {
  if (wantsNotifications()) {
    localStorage.setItem("notify", "off");
    return renderNotify();
  }
  if (!("Notification" in window) || !window.isSecureContext) return renderNotify(t("notifyUnsupported"));
  if ((await Notification.requestPermission()) !== "granted") return renderNotify(t("notifyBlocked"));
  const works = notify(t("notifyReady"), "ready");
  localStorage.setItem("notify", works ? "on" : "off");
  renderNotify(works ? "" : t("notifyUnsupported"));
});

// Moving around

/** Show at once what is known of the new place, and ask for the rest. */
function go() {
  const before = place;
  place = readAddress(location.hash);
  if (place.tab.kind === "session") followed = place.tab.value;
  if (!data) return;
  for (const id of ["sessions", "settings"]) $(id).hidePopover();
  if (!sameTab(before.tab, place.tab)) [limit, part] = [FINISHED, "session"];
  etag = "";
  render();
  if (before.open !== place.open) {
    if (place.open) startReading(true);
    else if (!wide.matches) list.querySelector(`[data-key="${CSS.escape(before.open ?? "")}"]`)?.focus();
  }
  showTab();
  poll();
}

addEventListener("hashchange", () => location.pathname !== "/login" && go());
wide.addEventListener("change", render);
addEventListener("resize", showTab);
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState !== "visible" || !data) return;
  reportSeen();
  poll();
});
$("sign-out").addEventListener("click", async () => {
  try {
    await call("/web/logout", {});
    signedOut("");
  } catch (error) {
    if (!(error instanceof Refusal)) throw error;
    if (error.message === "signed_out") signedOut("signed_out");
    else setLost(true);
  }
});

document.documentElement.lang = language;
if (place.tab.kind === "session") followed = place.tab.value;
$("tabs").setAttribute("aria-label", t("topics"));
list.setAttribute("aria-label", t("conversations"));
talk.setAttribute("aria-label", t("conversation"));
$("gear").setAttribute("aria-label", t("settings"));
$("sign-out").textContent = t("signOut");
$("write").append(h("span", { "aria-hidden": "true" }, "✎"), h("span", {}, t("write")));
renderNotify();
start();
