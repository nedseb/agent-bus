// The page: asks the bus for its state, and shows it. What comes from agents only goes through text nodes.

import {
  arrange,
  arrangeWaiting,
  decisionsAwaited,
  describe,
  firstLines,
  isGroup,
  linkify,
  clientName,
  merge,
  newDecisions,
  pickLanguage,
  sessionNames,
  sessionsAwaiting,
} from "./logic.js";
import { translator } from "./texts.js";

const VISIBLE_DELAY = 2000;
const HIDDEN_DELAY = 10000;

const language = pickLanguage(navigator.languages ?? []);
const t = translator(language);
const formats = {
  time: new Intl.DateTimeFormat(language, { hour: "2-digit", minute: "2-digit" }),
  day: new Intl.DateTimeFormat(language, { weekday: "long", day: "numeric", month: "long" }),
  short: new Intl.DateTimeFormat(language, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }),
  full: new Intl.DateTimeFormat(language, { dateStyle: "full", timeStyle: "medium" }),
};
const $ = (id) => document.getElementById(id);
const feed = $("feed");

let view = readView();
let data = null; // last state received
let names = new Map();
let messages = new Map(); // loaded messages of the view
let hasOlder = false;
let etag = "";
let opened = false; // the view was shown once
let awaited = null; // decisions of the user that were already known
let lostSince = null;
let timer = 0;
let request = null; // current poll, aborted when the view changes
let target = null; // message to show as soon as it is there
const expanded = new Set(); // long messages shown whole
const below = new Set(); // new messages the user has not reached yet
const above = new Set(); // new replies to questions higher up

// Elements

function h(tag, properties = {}, ...children) {
  const element = document.createElement(tag);
  for (const [name, value] of Object.entries(properties)) {
    if (value === undefined || value === false) continue;
    if (name.startsWith("on")) element.addEventListener(name.slice(2), value);
    else if (name === "class") element.className = value;
    else element.setAttribute(name, value === true ? "" : value);
  }
  element.append(...children.flat().filter((child) => child !== null && child !== undefined && child !== false));
  return element;
}

/** Make `children` the content of `parent` without touching those already in place. */
function sync(parent, children) {
  children.forEach((child, index) => {
    if (parent.childNodes[index] !== child) parent.insertBefore(child, parent.childNodes[index] ?? null);
  });
  while (parent.childNodes.length > children.length) parent.lastChild.remove();
}

const cache = new Map(); // key -> { content, element }: an element lives as long as its content is the same
let used = new Set();

function keep(key, content, build) {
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

/** Keep what the user opened and focused when an element is replaced. */
function restore(before, after) {
  const opened = [...before.querySelectorAll("details")];
  if (before.matches("details")) after.open = before.open;
  [...after.querySelectorAll("details")].forEach((details, i) => (details.open = opened[i]?.open ?? false));
  const focusable = "summary, button, a";
  const index = [...before.querySelectorAll(focusable)].indexOf(document.activeElement);
  if (index >= 0) queueMicrotask(() => after.querySelectorAll(focusable)[index]?.focus({ preventScroll: true }));
  if (before.dataset.id) watcher.unobserve(before);
}

const withLinks = (text) =>
  linkify(text).map((part) =>
    typeof part === "string" ? part : h("a", { href: part.url, target: "_blank", rel: "noopener noreferrer" }, part.url),
  );

const facts = (...pairs) =>
  h("dl", { class: "facts" }, pairs.filter(([, value]) => value).flatMap(([term, value]) => [h("dt", {}, term), h("dd", {}, value)]));

const nameOf = (id) => names.get(id) ?? id;
const clientOf = (id) => data.agents[id]?.client ?? id.split("@")[0];

function person(id) {
  if (id === "all") return h("span", { class: "everyone" }, t("everyone"));
  if (isGroup(id)) return h("span", { class: "everyone" }, t("everyoneIn", { topic: id.slice(1) }));
  const client = clientOf(id);
  const known = ["claude", "codex", "antigravity", "copilot-cli", "copilot-vscode", "opencode"].includes(client);
  return h("span", { class: known ? client : undefined, title: id }, nameOf(id));
}

const agentFacts = (id) => {
  const agent = data.agents[id] ?? {};
  return [
    [t("machine"), agent.machine],
    [t("folder"), agent.folder],
    [t("task"), agent.task],
    [t("title"), agent.title],
    [t("since"), agent.since && formats.short.format(new Date(agent.since * 1000))],
    [t("identifier"), id],
  ];
};

// Decisions of the user

/** Say where the user answers, and offer to hide what is settled. `body` says what to hide. */
function decisionBox(id, body, gone = false) {
  const hide = async (event) => {
    event.target.disabled = true;
    try {
      await call("/web/hide", body);
    } catch (error) {
      if (!(error instanceof Refusal)) throw error;
      event.target.disabled = false;
    }
    poll();
  };
  return h(
    "div",
    { class: "box" },
    h("p", {}, t("approvalTitle")),
    h("p", {}, t("approvalWhere")),
    // What is known under this name now describes another session
    h("div", {}, gone ? facts([t("identifier"), id]) : [h("strong", {}, clientName(clientOf(id))), facts(...agentFacts(id))]),
    h("button", { type: "button", title: t("hideHelp"), onclick: hide }, t("hide")),
  );
}

function waitElement(wait) {
  const date = new Date(wait.created_at * 1000);
  return keep(`wait ${wait.id}`, [wait, nameOf(wait.agent), data.agents[wait.agent]], () =>
    h(
      "article",
      { class: "message approval wait", "data-wait": wait.id },
      h(
        "div",
        { class: "head" },
        wait.gone ? h("span", {}, wait.agent) : person(wait.agent),
        h("time", { datetime: date.toISOString(), title: formats.full.format(date) }, formats.short.format(date)),
      ),
      h("p", { class: "subject" }, withLinks(wait.question)),
      decisionBox(wait.agent, { wait: wait.id }, wait.gone),
    ),
  );
}

// Messages

function messageElement(message, { orphan, dated }) {
  const state = describe(message, names, t);
  const date = new Date(message.created_at * 1000);
  const short = expanded.has(message.id) ? null : firstLines(message.body);
  const long = firstLines(message.body) !== null;
  const approvals = message.status.recipients.filter((r) => r.reply === "needs_user" && state.tone === "user");
  const toggle = () => {
    expanded.has(message.id) ? expanded.delete(message.id) : expanded.add(message.id);
    render();
  };
  const reading = (r) => {
    if (r.reply) return t(r.reply === "answered" ? "personAnswered" : "personNeedsUser");
    if (!r.read) return t("personUnread");
    return t(message.expects_reply ? "personRead" : "personReadOnly");
  };
  const classes = ["message", isGroup(message.to) && "group", approvals.length > 0 && "approval"];
  return h(
    "article",
    { class: classes.filter(Boolean).join(" "), "data-id": message.id },
    h(
      "div",
      { class: "head" },
      person(message.from),
      h("span", {}, h("span", { class: "arrow", role: "img", "aria-label": t("to") }, "→ "), person(message.to)),
      h("time", { datetime: date.toISOString(), title: formats.full.format(date) }, (dated ? formats.short : formats.time).format(date)),
    ),
    orphan && h("p", { class: "quiet" }, t("replyTo", { id: message.reply_to })),
    message.subject && h("p", { class: "subject" }, withLinks(message.subject)),
    h("p", { class: "body" }, withLinks(short ?? message.body)),
    long && h("button", { type: "button", "aria-expanded": String(short === null), onclick: toggle }, t(short === null ? "showLess" : "showMore")),
    // Several sessions can wait in one request: each is hidden on its own
    approvals.map((r) => decisionBox(r.agent_id, { reply: r.reply_id })),
    h(
      "details",
      { class: "state" },
      h("summary", { class: state.tone }, state.text),
      facts(
        [t("sender"), message.from],
        ...message.status.recipients.map((r, i) => [i ? " " : t("recipients"), `${r.agent_id} · ${reading(r)}`]),
      ),
    ),
  );
}

function messageIn(thread, message, options) {
  const { seen, ...content } = message;
  const people = [message.from, message.to, ...message.status.recipients.map((r) => r.agent_id)];
  const shown = [content, options, expanded.has(message.id), people.map((id) => [nameOf(id), data.agents[id]])];
  const element = keep(`message ${thread}/${message.id}`, shown, () => messageElement(message, options));
  element.classList.toggle("new", !seen);
  watcher.observe(element);
  return element;
}

function threadElement({ message, replies }, dated) {
  const element = keep(`thread ${message.id}`, null, () => h("div", { class: "thread" }, h("div"), h("div", { class: "replies" })));
  const orphan = message.reply_to !== null && !dated;
  const first = messageIn(message.id, message, { orphan, dated });
  if (element.firstChild !== first) element.firstChild.replaceWith(first);
  sync(element.lastChild, replies.map((reply) => messageIn(message.id, reply, { orphan: false, dated })));
  return element;
}

function feedContent() {
  const list = [...messages.values()];
  if (view.kind === "waiting") {
    const { current, older } = arrangeWaiting(list);
    const { waits } = data.waiting;
    const content = waits.filter((wait) => !wait.older).map(waitElement);
    const oldWaits = waits.filter((wait) => wait.older).map(waitElement);
    content.push(...current.map((thread) => threadElement(thread, true)));
    if (!content.length) content.push(keep("empty waiting", null, () => h("p", { class: "empty" }, t("emptyWaiting"))));
    if (older.length + oldWaits.length) {
      const group = keep("older", null, () => h("details", { class: "older" }, h("summary"), h("div")));
      group.firstChild.textContent = t("older", { n: older.length + oldWaits.length });
      sync(group.lastChild, [...oldWaits, ...older.map((thread) => threadElement(thread, true))]);
      content.push(group);
    }
    return content;
  }
  if (!list.length) {
    const text = view.kind === "topic" ? "emptyTopic" : "emptyAll";
    return [keep(text, null, () => h("p", { class: "empty" }, view.kind === "topic" ? t("emptyTopic") : t("emptyAll")))];
  }
  const content = [];
  if (hasOlder) content.push(keep("load", null, () => h("button", { type: "button", onclick: loadOlder }, t("loadOlder"))));
  let day = "";
  for (const thread of arrange(list)) {
    const date = new Date(thread.message.created_at * 1000);
    if (date.toDateString() !== day) {
      day = date.toDateString();
      content.push(keep(`day ${day}`, null, () => h("p", { class: "day" }, formats.day.format(date))));
    }
    content.push(threadElement(thread, false));
  }
  return content;
}

// Topics and sessions

function viewLink(href, label, n, countText, { current, user } = {}) {
  return keep(`view ${href}`, [label, n, current, user], () =>
    h(
      "a",
      { href, "aria-current": current && "page" },
      h("span", {}, label),
      n > 0 && h("span", { class: user ? "count user" : "count", title: t(countText, { n }), "aria-label": t(countText, { n }) }, n),
    ),
  );
}

function sessionElement(session) {
  const states = { working: "working", idle: "idle", watching: "watching", offline: "off" };
  const alone = session.topics.length === 0;
  return keep(`session ${session.id}`, [session, nameOf(session.id), data.agents[session.id]], () =>
    h(
      "details",
      { class: "session" },
      h(
        "summary",
        {},
        h("span", { class: `dot ${session.state}` }),
        h("span", { class: `name ${clientOf(session.id).replace(/[^\w-]/g, "")}` }, nameOf(session.id)),
        h("small", {}, t(states[session.state])),
      ),
      facts(...agentFacts(session.id), [t("topics"), alone ? t("noTopic") : session.topics.map((topic) => `# ${topic}`).join(", ")]),
    ),
  );
}

function renderSide() {
  const { waiting, topics } = data;
  const isTopic = view.kind === "topic";
  sync($("views"), [
    viewLink("#waiting", t("waiting"), waiting.count, "waitingCount", {
      current: view.kind === "waiting",
      user: decisionsAwaited(waiting).length > 0,
    }),
    viewLink("#all", t("everything"), data.unseen, "unseen", { current: view.kind === "all" }),
    keep("caption topics", null, () => h("h2", { class: "caption" }, t("topics"))),
    ...topics.map(({ name, unseen }) =>
      viewLink(`#topic/${encodeURIComponent(name)}`, `# ${name}`, unseen, "unseen", { current: isTopic && view.topic === name }),
    ),
  ]);

  const listed = data.sessions.filter((session) => !isTopic || session.topics.includes(view.topic));
  const order = ["working", "watching", "idle"];
  const active = listed
    .filter((session) => session.state !== "offline")
    .sort((a, b) => order.indexOf(a.state) - order.indexOf(b.state) || nameOf(a.id).localeCompare(nameOf(b.id)));
  const offline = listed.filter((session) => session.state === "offline");
  const caption = isTopic ? t("inTopic", { topic: view.topic }) : t("sessions");
  const content = [keep("caption sessions", caption, () => h("h2", { class: "caption" }, caption)), ...active.map(sessionElement)];
  if (isTopic && !active.length) content.push(keep("no session", null, () => h("p", { class: "quiet" }, t("noSession"))));
  if (offline.length) {
    const group = keep("offline", null, () => h("details", { class: "offline" }, h("summary"), h("div")));
    group.firstChild.textContent = t("offline", { n: offline.length });
    sync(group.lastChild, offline.map(sessionElement));
    content.push(group);
  }
  sync($("sessions"), content);
}

// Scrolling, and what the user has seen

const atEnd = () => feed.scrollHeight - feed.scrollTop - feed.clientHeight < 40;
const inView = new Set(); // elements on screen
const reported = new Set(); // messages already reported as seen

const watcher = new IntersectionObserver(
  (entries) => {
    for (const { target: element, isIntersecting, intersectionRatio, intersectionRect } of entries) {
      // Half of a message, or a good part of a tall one
      if (isIntersecting && (intersectionRatio >= 0.5 || intersectionRect.height >= 120)) inView.add(element);
      else inView.delete(element);
    }
    noticeSeen();
  },
  { root: feed, threshold: [0, 0.25, 0.5, 1] },
);

let seenTimer = 0;
function noticeSeen() {
  if (document.visibilityState !== "visible") return;
  for (const element of inView) {
    const id = Number(element.dataset.id);
    below.delete(id);
    above.delete(id);
  }
  renderPills();
  clearTimeout(seenTimer);
  seenTimer = setTimeout(reportSeen, 600);
}

async function reportSeen() {
  if (document.visibilityState !== "visible" || !data) return;
  for (const element of inView) if (!element.isConnected) inView.delete(element);
  const ids = [...new Set([...inView].map((element) => Number(element.dataset.id)))];
  const fresh = ids.filter((id) => messages.get(id)?.seen === false && !reported.has(id));
  if (!fresh.length) return;
  fresh.forEach((id) => reported.add(id));
  try {
    await call("/web/seen", { ids: fresh });
    schedule(0);
  } catch {
    fresh.forEach((id) => reported.delete(id));
  }
}

/** Find a message by its number, or the card of a wait ("wait 12"). */
const elementOf = (id) => feed.querySelector(typeof id === "string" ? `[data-wait="${CSS.escape(id.slice(5))}"]` : `[data-id="${Number(id)}"]`);

function show(id) {
  const element = elementOf(id);
  if (!element) return false;
  element.closest("details.older")?.setAttribute("open", "");
  feed.classList.add("smooth");
  element.scrollIntoView({ block: "center" });
  feed.classList.remove("smooth");
  element.classList.add("found");
  setTimeout(() => element.classList.remove("found"), 2000);
  return true;
}

function renderPills() {
  const pills = [];
  if (above.size) {
    const id = Math.min(...above);
    pills.push(keep("pill above", id, () => h("button", { type: "button", onclick: () => show(id) }, `↑ ${t("newReply")}`)));
  }
  if (below.size) {
    const n = below.size;
    const down = () => (feed.scrollTop = feed.scrollHeight);
    pills.push(keep("pill below", n, () => h("button", { type: "button", onclick: down }, `↓ ${t("messages", { n })}`)));
  }
  sync($("pills"), pills);
}

function render(fresh = []) {
  if (!data) return;
  used = new Set(["pill above", "pill below"]);
  names = sessionNames(data.agents, (time) => formats.short.format(new Date(time * 1000)));
  const follow = view.kind !== "waiting" && (!opened || atEnd());
  const top = feed.getBoundingClientRect().top;
  const anchor = [...feed.querySelectorAll("[data-id]")].find((element) => element.getBoundingClientRect().bottom > top);
  const offset = anchor?.getBoundingClientRect().top;
  const anchorId = anchor?.dataset.id;

  const heading = { all: t("everything"), waiting: t("waiting"), topic: `# ${view.topic}` }[view.kind];
  $("title").textContent = heading;
  const approvals = sessionsAwaiting(decisionsAwaited(data.waiting), data.agents);
  document.title = `${approvals ? `(${approvals}) ` : ""}${heading} · agent-bus`;
  $("waiting-shortcut").replaceChildren(
    t("waiting"),
    h("span", { class: approvals ? "count user" : "count", "aria-label": t("waitingCount", { n: data.waiting.count }) }, data.waiting.count),
  );
  renderSide();
  sync(feed, feedContent());
  for (const key of cache.keys()) if (!used.has(key)) cache.delete(key);

  if (follow) feed.scrollTop = feed.scrollHeight;
  else if (!opened) feed.scrollTop = 0;
  else if (anchorId) {
    const element = anchor.isConnected ? anchor : elementOf(anchorId);
    if (element) feed.scrollTop += element.getBoundingClientRect().top - offset;
  }
  if (opened && view.kind !== "waiting") {
    const { top, bottom } = feed.getBoundingClientRect();
    for (const id of fresh) {
      const place = elementOf(id)?.getBoundingClientRect();
      if (place && place.bottom < top) above.add(id);
      else if (place && place.top > bottom) below.add(id);
    }
  }
  opened = true;
  renderPills();
  if (target !== null && show(target)) target = null;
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

const viewQuery = () => `view=${encodeURIComponent(view.kind === "topic" ? `topic:${view.topic}` : view.kind)}`;

function schedule(delay) {
  clearTimeout(timer);
  timer = setTimeout(poll, delay ?? (document.visibilityState === "visible" ? VISIBLE_DELAY : HIDDEN_DELAY));
}

async function poll() {
  clearTimeout(timer);
  request?.abort();
  const current = (request = new AbortController());
  const timeout = setTimeout(() => current.abort(), 10000);
  try {
    const response = await call(`/web/state?${viewQuery()}`, null, {
      signal: current.signal,
      headers: etag ? { "If-None-Match": etag } : {},
    });
    if (current !== request) return;
    setLost(false);
    if (response) {
      etag = response.etag;
      await receive(response.content, current);
    }
  } catch (error) {
    if (!(error instanceof Refusal)) throw error;
    if (current !== request) return;
    if (error.message === "signed_out") return signedOut(data ? "signed_out" : "");
    if (error.message === "unknown_topic") return void (location.hash = "#all");
    setLost(true);
  } finally {
    clearTimeout(timeout);
    if (current === request && !$("app").hidden) schedule();
  }
}

async function receive(next, current) {
  const fresh = next.messages.filter((m) => !messages.has(m.id)).map((m) => m.id);
  if (view.kind === "waiting") {
    messages = new Map(next.messages.map((m) => [m.id, m]));
  } else {
    const first = next.messages[0]?.id;
    const merged = merge(messages, next.messages, next.has_older);
    if (!messages.size || merged.keys().next().value === first) hasOlder = next.has_older;
    messages = merged;
    // The state of a question above the last messages changes when a reply arrives
    const received = new Set(next.messages.map((m) => m.id));
    const parents = next.messages.filter((m) => fresh.includes(m.id) && messages.has(m.reply_to) && !received.has(m.reply_to));
    if (opened && parents.length) {
      const { content } = await call(`/web/messages?ids=${[...new Set(parents.map((m) => m.reply_to))].join(",")}`);
      if (current !== request) return;
      for (const message of content.messages) messages.set(message.id, message);
    }
  }
  data = next;
  $("app").hidden = false;
  $("sign-in").hidden = true;
  render(fresh);
  notifyApprovals();
}

async function loadOlder() {
  const before = messages.keys().next().value;
  const asked = view;
  try {
    const { content: page } = await call(`/web/messages?${viewQuery()}&before=${before}`);
    if (view !== asked) return;
    messages = new Map([...page.messages.map((m) => [m.id, m]), ...messages]);
    hasOlder = page.has_older;
    const focused = document.activeElement;
    render();
    if (!focused?.isConnected) feed.focus({ preventScroll: true });
  } catch (error) {
    if (!(error instanceof Refusal)) throw error;
    setLost(true);
  }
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
  request = null;
  data = null;
  awaited = null;
  lostSince = null;
  resetView();
  for (const kept of [cache, expanded, reported]) kept.clear();
  for (const id of ["feed", "views", "sessions", "pills"]) $(id).replaceChildren();
  showSignIn(reason && t(`error_${reason}`));
}

async function start() {
  if (location.pathname === "/login") {
    const code = location.hash.slice(1);
    history.replaceState(null, "", "/"); // the code must not stay in the address bar
    view = readView();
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
  const decisions = decisionsAwaited(data.waiting);
  const found = newDecisions(awaited, decisions);
  awaited ??= new Set();
  decisions.forEach((decision) => awaited.add(decision.key));
  if (!wantsNotifications() || (document.visibilityState === "visible" && document.hasFocus())) return;
  for (const decision of found) {
    notify(t("notifyTitle", { name: decision.gone ? decision.agent : nameOf(decision.agent) }), `approval-${decision.key}`, () => {
      target = decision.target;
      if (view.kind === "waiting") render();
      else location.hash = "#waiting";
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

function readView() {
  const hash = location.hash.slice(1);
  if (hash === "waiting") return { kind: "waiting" };
  if (hash.startsWith("topic/")) {
    try {
      return { kind: "topic", topic: decodeURIComponent(hash.slice(6)) };
    } catch {
      return { kind: "all" };
    }
  }
  return { kind: "all" };
}

function resetView() {
  messages = new Map();
  hasOlder = false;
  etag = "";
  opened = false;
  below.clear();
  above.clear();
  inView.clear();
  watcher.disconnect();
}

function setMenu(open) {
  document.body.classList.toggle("menu-open", open);
  $("menu").setAttribute("aria-expanded", String(open));
  $("menu").textContent = open ? t("close") : t("menu");
}

addEventListener("hashchange", () => {
  if (location.pathname === "/login") return;
  setMenu(false);
  view = readView();
  resetView();
  feed.replaceChildren(h("p", { class: "empty" }, t("loading")));
  renderPills();
  poll();
});
$("menu").addEventListener("click", () => setMenu(!document.body.classList.contains("menu-open")));
$("views").addEventListener("click", (event) => event.target.closest("a") && setMenu(false));
addEventListener("keydown", (event) => {
  if (event.key !== "Escape" || !document.body.classList.contains("menu-open")) return;
  setMenu(false);
  $("menu").focus();
});
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState !== "visible" || !data) return;
  noticeSeen();
  poll();
});
$("sign-out").addEventListener("click", async () => {
  try {
    await call("/web/logout", {});
    signedOut("");
  } catch (error) {
    if (error.message === "signed_out") signedOut("signed_out");
    else setLost(true);
  }
});

document.documentElement.lang = language;
$("sign-out").textContent = t("signOut");
setMenu(false);
renderNotify();
start();
