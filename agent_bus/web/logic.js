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
const NAME_LENGTH = 60;
const MAX_STOPS = 6;
const COLORS = 5;

export function pickLanguage(preferred) {
  const found = preferred.map((tag) => tag.toLowerCase().split("-")[0]).find((tag) => tag === "fr" || tag === "en");
  return found ?? "en";
}

export const clientName = (client) => CLIENTS[client] ?? client;

export const isGroup = (target) => target === "all" || target.startsWith("#");

// Names

/** Cut a long title after a word, or inside it when it has no space. */
function shortTitle(title) {
  const characters = [...title];
  if (characters.length <= NAME_LENGTH) return title;
  const start = characters.slice(0, NAME_LENGTH - 1).join("");
  const wordsEnd = characters[NAME_LENGTH - 1] === " " ? start.length : start.lastIndexOf(" ");
  return `${wordsEnd > 0 ? start.slice(0, wordsEnd) : start}…`;
}

/**
 * Return { client, name, text } for every known identifier. The name is the task of the session, or the title of its
 * conversation, or its folder and when the bus first saw it, which `when` writes.
 */
export function sessionNames(agents, { when, unidentified }) {
  const names = new Map();
  for (const [id, agent] of Object.entries(agents)) {
    const place = `${agent.folder || agent.machine}, ${when(agent.since)}`;
    names.set(id, agent.task || shortTitle(agent.title) || (agent.identified ? place : unidentified));
  }
  // Names that several sessions of a client share
  const shared = () => {
    const sessions = new Map();
    const key = (id, name) => `${agents[id].client} ${name}`;
    for (const [id, name] of names) sessions.set(key(id, name), (sessions.get(key(id, name)) ?? new Set()).add(agents[id].session));
    return [...names].filter(([id, name]) => sessions.get(key(id, name)).size > 1);
  };
  for (const [id, name] of shared()) {
    const agent = agents[id];
    if (agent.task || agent.title) names.set(id, `${name} (${when(agent.since)})`);
  }
  // An identifier can be the name of another session: repeat until each has its own
  for (let left = shared(); left.length; left = shared()) {
    const before = left.filter(([id, name]) => name !== id);
    if (!before.length) break;
    for (const [id] of before) names.set(id, id);
  }
  return new Map(
    [...names].map(([id, name]) => {
      const client = clientName(agents[id].client);
      return [id, { client, name, text: `${client} · ${name}` }];
    }),
  );
}

const sessionOf = (id, agents) => agents[id]?.session ?? id;

/** Count the sessions of each client among identifiers: Map of client -> Set of sessions. */
function clientsOf(ids, names, agents) {
  const clients = new Map();
  for (const id of ids) {
    const client = names.get(id)?.client ?? id;
    clients.set(client, (clients.get(client) ?? new Set()).add(sessionOf(id, agents)));
  }
  return clients;
}

/** Name those who take part in a conversation: the client, with a `detail` when two of its sessions are there. */
export function peopleNames(ids, names, agents) {
  const clients = clientsOf(ids, names, agents);
  return new Map(
    ids.map((id) => {
      const { client = id, name = "" } = names.get(id) ?? {};
      return [id, { client, detail: clients.get(client).size > 1 ? name : "" }];
    }),
  );
}

/** Join names in a sentence, as "2 Claude and Codex". */
export function listPeople(ids, names, agents, language) {
  const parts = [...clientsOf(ids, names, agents)].map(([client, { size }]) => (size > 1 ? `${size} ${client}` : client));
  return new Intl.ListFormat(language).format(parts);
}

// Conversations

/** Say who takes part in a conversation, or which group its first message was sent to. */
export function who({ to, people, count }, names, agents, t, language) {
  let text = listPeople(people, names, agents, language);
  if (to) {
    const name = listPeople(people.slice(0, 1), names, agents, language);
    text = to === "all" ? t("toEveryone", { name }) : t("toGroup", { name, topic: to.slice(1) });
  }
  return count > 1 ? `${text}, ${t("messageCount", { n: count })}` : text;
}

/** Say what a conversation waits for, from its last request without an answer. */
export function progress({ pending }, names, agents, t, language) {
  const request = pending.at(-1);
  if (!request) return "";
  const { total, answered, missing } = request;
  if (total === 0) return t("nobody");
  const name = listPeople(missing, names, agents, language);
  if (request.expects_reply === "everyone") {
    return name ? t("repliesMissing", { answered, total, name }) : t("replies", { answered, total });
  }
  if (!name) return "";
  return isGroup(request.to) ? t("waitingAnswer") : t("waitingFor", { name });
}

/** Return the stops of a conversation: how many replies came, and { agent, text } for each one still missing. */
export function stops({ pending }, names, agents, t) {
  const last = pending.at(-1);
  if (!last) return { answered: 0, missing: [] };
  const missing = new Map();
  for (const request of pending) {
    if (!request.missing.length) continue;
    if (request.expects_reply !== "everyone" && isGroup(request.to)) {
      missing.set("anyone", { agent: null, text: t("replyExpected") });
      continue;
    }
    const people = peopleNames(request.missing, names, agents);
    for (const [agent, { client, detail }] of people) {
      missing.set(agent, { agent, text: t("replyExpectedFrom", { name: detail ? `${client} (${detail})` : client }) });
    }
  }
  const all = [...missing.values()];
  return {
    answered: last.expects_reply === "everyone" ? last.answered : 1,
    missing: all.length > MAX_STOPS ? [{ agent: null, text: t("repliesExpected", { n: all.length }) }] : all,
  };
}

const bare = (subject) => subject.replace(/^(\s*re\s*:)+\s*/i, "").trim().toLowerCase();

/** Tell whether a message moves to another subject than the one before. */
export const subjectChange = (before, subject) => subject !== "" && bare(before) !== bare(subject);

/** Return the class of the line of a topic, always the same for a name. */
export function lineColor(topic) {
  if (!topic) return "";
  let sum = 0;
  for (const character of topic) sum = (sum * 53 + character.codePointAt(0)) % 100003;
  return `line-${(sum % COLORS) + 1}`;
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
    cut = `${cut.trimEnd()}…`;
  }
  cut = cut.trimEnd();
  const fences = cut.split("\n").filter((line) => line.trimStart().startsWith("```")).length;
  return fences % 2 ? `${cut}\n\`\`\`` : cut; // a block of code that is cut stays one
}

// Decisions of the user

/**
 * Return what waits for the user in a tab: { current, older }, oldest first. An entry is a conversation with a reply
 * that waits for them, or the question that a session reported alone.
 */
export function approvalEntries({ conversations, awaited }, tab) {
  const entries = conversations
    .filter((conversation) => conversation.group === "approval")
    .map(({ id, title, topic, approvals }) => {
      return { key: `message/${id}`, title, topic, agents: approvals.map((a) => a.agent), gone: false, at: approvals[0].at };
    });
  const belongs = (wait) =>
    tab.kind === "all" || (tab.kind === "topic" ? wait.topics.includes(tab.value) : wait.session === tab.value);
  const waits = awaited.waits.filter(belongs).map(({ id, question, agent, gone, older, created_at: at }) => {
    return { key: `wait/${id}`, title: question, topic: "", agents: [agent], gone, at, older };
  });
  const oldestFirst = (list) => list.sort((a, b) => a.at - b.at);
  return {
    current: oldestFirst([...entries, ...waits.filter((wait) => !wait.older)]),
    older: oldestFirst(waits.filter((wait) => wait.older)),
  };
}

/** Return the decisions that the user must take now, said in a reply or reported alone. `target` is what to show. */
export function decisionsAwaited({ approvals, waits }) {
  return [
    ...approvals.map(({ conversation, reply, agent }) => {
      return { key: `reply ${reply}`, agent, gone: false, session: undefined, target: `message/${conversation}` };
    }),
    ...waits.filter((wait) => !wait.older).map(({ id, agent, gone, session }) => {
      return { key: `wait ${id}`, agent, gone, session, target: `wait/${id}` };
    }),
  ];
}

/** Count the sessions that wait for the user: one of them can do it in two ways. */
export const sessionsAwaiting = (decisions, agents) =>
  new Set(decisions.map(({ agent, session }) => session ?? sessionOf(agent, agents))).size;

/** Return the decisions that were not there before; `known` is null when the page opens. */
export function newDecisions(known, decisions) {
  return known === null ? [] : decisions.filter((decision) => !known.has(decision.key));
}

// Addresses: #all, #topic/wiki, #session/…, then what is open in this tab: /message/12 or /wait/3

const ALL = { kind: "all", value: "" };

export function address({ kind, value }, open = null) {
  return `#${kind}${kind === "all" ? "" : `/${encodeURIComponent(value)}`}${open ? `/${open}` : ""}`;
}

export function readAddress(hash) {
  const parts = hash.slice(1).split("/");
  let tab = ALL;
  if (["topic", "session"].includes(parts[0]) && parts[1]) {
    try {
      tab = { kind: parts[0], value: decodeURIComponent(parts[1]) };
    } catch {
      return { tab, open: null };
    }
  }
  const open = parts.slice(tab === ALL ? 1 : 2).join("/");
  return { tab, open: /^(message|wait)\/\d+$/.test(open) ? open : null };
}
