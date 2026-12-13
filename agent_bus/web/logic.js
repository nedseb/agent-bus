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

export const clientName = (client) => CLIENTS[client] ?? client;

/** Return the readable name of every known identifier. */
export function sessionNames(agents) {
  const short = (id, agent) => (id.includes(":") ? id.slice(id.indexOf(":") + 1) : agent.machine || id);
  const names = new Map();
  const sessions = new Map(); // readable name -> sessions that would have it
  for (const [id, agent] of Object.entries(agents)) {
    const name = `${clientName(agent.client)} · ${agent.task || short(id, agent)}`;
    names.set(id, name);
    sessions.set(name, (sessions.get(name) ?? new Set()).add(agent.session));
  }
  for (const [id, name] of names) {
    if (sessions.get(name).size < 2) continue;
    const agent = agents[id];
    names.set(id, `${name} (${agent.task ? short(id, agent) : agent.machine})`);
  }
  // Same task, short identifier and client on two machines: the full identifier remains
  const taken = new Map();
  for (const [id, name] of names) taken.set(name, (taken.get(name) ?? new Set()).add(agents[id].session));
  for (const [id, name] of names) if (taken.get(name).size > 1) names.set(id, id);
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

/** Return the approvals that were not there before; `known` is null when the page opens. */
export function newApprovals(known, approvals) {
  return known === null ? [] : approvals.filter((approval) => !known.has(approval.reply));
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
