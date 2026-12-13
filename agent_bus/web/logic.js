// What the page decides, without touching the document: tested by tests/web/logic.test.mjs.

const CLIENTS = {
  claude: "Claude",
  codex: "Codex",
  antigravity: "Antigravity",
  "copilot-cli": "Copilot",
  "copilot-vscode": "Copilot (VS Code)",
  opencode: "OpenCode",
};
const MAX_LINES = 6;
const MAX_CHARS = 600;

export function pickLanguage(preferred) {
  const found = preferred.map((tag) => tag.toLowerCase().split("-")[0]).find((tag) => tag === "fr" || tag === "en");
  return found ?? "en";
}

/** Split a text into strings and { url } for its http(s) addresses. */
export function linkify(text) {
  const parts = [];
  let from = 0;
  for (const match of text.matchAll(/https?:\/\/[^\s<>"`]+/g)) {
    let url = match[0].replace(/[.,;:!?'*]+$/, "");
    // A closing bracket belongs to the sentence unless the address opened it
    while (/[)\]]$/.test(url) && count(url, url.at(-1)) > count(url, url.at(-1) === ")" ? "(" : "[")) {
      url = url.slice(0, -1).replace(/[.,;:!?'*]+$/, "");
    }
    if (!URL.canParse(url)) continue;
    if (match.index > from) parts.push(text.slice(from, match.index));
    parts.push({ url });
    from = match.index + url.length;
  }
  if (from < text.length) parts.push(text.slice(from));
  return parts;
}

const count = (text, character) => text.split(character).length - 1;

const TITLE_LENGTH = 40;

export const clientName = (client) => CLIENTS[client] ?? client;

/** Cut a long title after a word, or inside it when it has no space. */
function shortTitle(title) {
  const characters = [...title];
  if (characters.length <= TITLE_LENGTH) return title;
  const start = characters.slice(0, TITLE_LENGTH - 1).join("");
  const wordsEnd = characters[TITLE_LENGTH - 1] === " " ? start.length : start.lastIndexOf(" ");
  return `${wordsEnd > 0 ? start.slice(0, wordsEnd) : start}…`;
}

/**
 * Return the readable name of every known identifier: the task of the session, or the title of its conversation, or
 * its folder and when the bus first saw it. `when` writes this time.
 */
export function sessionNames(agents, when) {
  const names = new Map();
  for (const [id, agent] of Object.entries(agents)) {
    const place = agent.folder || agent.machine;
    const parts = agent.task ? [agent.task] : agent.title ? [shortTitle(agent.title), place] : [place, when(agent.since)];
    names.set(id, [clientName(agent.client), ...parts].filter(Boolean).join(" · "));
  }
  // Names that several sessions share
  const shared = () => {
    const sessions = new Map();
    for (const [id, name] of names) sessions.set(name, (sessions.get(name) ?? new Set()).add(agents[id].session));
    return [...names].filter(([, name]) => sessions.get(name).size > 1);
  };
  for (const [id, name] of shared()) {
    const agent = agents[id];
    if (agent.task || agent.title) names.set(id, `${name} (${when(agent.since)})`);
  }
  // An identifier can be the name of another session: repeat until each has its own
  for (let left = shared(); left.length; left = shared()) for (const [id] of left) names.set(id, id);
  return names;
}

/** Group messages (in order) into questions and their replies. */
export function arrange(messages) {
  const threads = [];
  const threadOf = new Map();
  for (const message of messages) {
    const parent = threadOf.get(message.reply_to);
    const thread = parent ?? { message, replies: [] };
    if (parent) parent.replies.push(message);
    else threads.push(thread);
    threadOf.set(message.id, thread);
  }
  return threads;
}

/** Group waiting requests with their replies: { current, older }, those that wait for the user first. */
export function arrangeWaiting(messages) {
  const threads = messages
    .filter((m) => m.expects_reply && !["answered", "closed"].includes(m.status.state))
    .map((message) => ({ message, replies: messages.filter((m) => m.reply_to === message.id) }));
  const approvalsFirst = (list) => {
    const awaited = (thread) => thread.message.status.state === "needs_user";
    return [...list.filter(awaited), ...list.filter((thread) => !awaited(thread))];
  };
  return {
    current: approvalsFirst(threads.filter((thread) => !thread.message.older)),
    older: approvalsFirst(threads.filter((thread) => thread.message.older)),
  };
}

export const isGroup = (target) => target === "all" || target.startsWith("#");

/** Say the state of a message in words, with a tone: plain, wait, user or done. */
export function describe(message, names, t) {
  const { state, read, total, answered, recipients } = message.status;
  const list = (reply) =>
    recipients
      .filter((r) => r.reply === reply)
      .map((r) => names.get(r.agent_id) ?? r.agent_id)
      .join(", ");
  const everyone = message.expects_reply === "everyone";
  if (state === "closed") return { text: t("closed"), tone: "done" };
  if (total === 0) return { text: t("nobody"), tone: "plain" };
  if (state === "answered") {
    return { text: everyone ? t("answeredCount", { answered, total }) : t("answeredBy", { name: list("answered") }), tone: "done" };
  }
  if (state === "needs_user") {
    const approval = t("needsApproval", { name: list("needs_user") });
    return { text: everyone ? `${t("answeredCount", { answered, total })} · ${approval}` : approval, tone: "user" };
  }
  if (message.expects_reply) {
    if (everyone && answered) return { text: t("answeredCount", { answered, total }), tone: "wait" };
    if (state === "unread") return { text: t("unread"), tone: "wait" };
    if (!isGroup(message.to)) return { text: t("waitingFor", { name: names.get(message.to) ?? message.to }), tone: "wait" };
    return { text: `${t("waitingAnswer")} · ${t("readCount", { read, total }).toLowerCase()}`, tone: "wait" };
  }
  if (isGroup(message.to)) return { text: t("readCount", { read, total }), tone: "plain" };
  return { text: state === "read" ? t("read") : t("unread"), tone: "plain" };
}

/** Return the beginning of a long text, or null if it is short enough to be shown whole. */
export function firstLines(text) {
  const lines = text.split("\n");
  if (lines.length <= MAX_LINES + 1 && text.length <= MAX_CHARS * 1.25) return null;
  let cut = lines.slice(0, MAX_LINES).join("\n");
  if (cut.length > MAX_CHARS) {
    cut = cut.slice(0, MAX_CHARS);
    const space = cut.search(/\s\S*$/);
    if (space > MAX_CHARS / 2) cut = cut.slice(0, space);
  }
  return cut.trimEnd();
}

/** Return the decisions that the user must take now, said in a reply or reported alone. `target` is what to show. */
export function decisionsAwaited({ approvals, waits }) {
  return [
    ...approvals.map(({ request, reply, agent }) => ({ key: `reply ${reply}`, agent, gone: false, session: undefined, target: request })),
    ...waits.filter((wait) => !wait.older).map(({ id, agent, gone, session }) => ({ key: `wait ${id}`, agent, gone, session, target: `wait ${id}` })),
  ];
}

/** Count the sessions that wait for the user: one of them can do it in two ways. */
export const sessionsAwaiting = (decisions, agents) => new Set(decisions.map(({ agent, session }) => session ?? agents[agent]?.session ?? agent)).size;

/** Return the decisions that were not there before; `known` is null when the page opens. */
export function newDecisions(known, decisions) {
  return known === null ? [] : decisions.filter((decision) => !known.has(decision.key));
}

/**
 * Add messages to those already loaded, in order. `hasOlder` says that the server has messages before the
 * first one received: if they were not loaded, keep only the new page rather than hide a hole.
 */
export function merge(known, messages, hasOlder) {
  const last = Math.max(...known.keys());
  const hole = hasOlder && known.size > 0 && messages.length > 0 && messages[0].id > last;
  const all = new Map(hole ? [] : known);
  for (const message of messages) all.set(message.id, message);
  return new Map([...all].sort(([a], [b]) => a - b));
}
