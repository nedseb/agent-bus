// What the page decides, without touching the document: tested by tests/web/logic.test.mjs.

export const USER = "user"; // their name on the bus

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
export function sessionNames(agents, { when }) {
  const names = new Map();
  for (const [id, agent] of Object.entries(agents)) {
    const place = `${agent.folder || agent.machine}, ${when(agent.since)}`;
    names.set(id, agent.task || shortTitle(agent.title) || place);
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

/** Say which session wrote a message, beside its client: its name when it has a real one, or when the client is not enough. */
export function besideClient(id, people, names, agents) {
  const { task, title } = agents[id] ?? {};
  return task || title ? names.get(id).name : (people.get(id)?.detail ?? "");
}

/** Join names in a sentence, as "2 Claude and Codex". */
export function listPeople(ids, names, agents, language) {
  const parts = [...clientsOf(ids, names, agents)].map(([client, { size }]) => (size > 1 ? `${size} ${client}` : client));
  return new Intl.ListFormat(language).format(parts);
}

// Conversations

/** Say who takes part in a conversation, or who started it and for which topic. */
export function who({ to, people, count }, names, agents, t, language) {
  let text = listPeople(people, names, agents, language);
  if (to) {
    const name = listPeople(people.slice(0, 1), names, agents, language);
    text = to === "all" ? name : t("toGroup", { name, topic: to.slice(1) });
  }
  return count > 1 ? `${text}, ${t("messageCount", { n: count })}` : text;
}

/** Say what a conversation waits for, from its last request without an answer. */
export function progress({ pending }, names, agents, t, language) {
  const request = pending.at(-1);
  if (!request) return "";
  const { total, answered, missing } = request;
  if (total === 0) return t("nobody");
  if (request.to === USER) return t("waitingForYou");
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
    if (request.to === USER) {
      missing.set(USER, { agent: USER, text: t("replyExpectedFromYou") });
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
 * Return what waits for the user in a tab, oldest first. An entry is a conversation with a reply
 * that waits for them, or with a `question` to them, or the question that a session reported alone.
 */
export function approvalEntries({ conversations, awaited }, tab) {
  const entries = conversations
    .filter((conversation) => conversation.group === "approval")
    .map(({ id, title, topic, approvals, questions }) => {
      // An approval is given elsewhere: say it first
      const question = !approvals.length;
      const agents = (question ? questions : approvals).map((found) => found.agent);
      const at = Math.min(...[...approvals, ...questions].map((found) => found.at));
      return { key: `message/${id}`, title, topic, agents, gone: false, question, at };
    });
  const belongs = (wait) =>
    tab.kind === "all" || (tab.kind === "topic" ? wait.topics.includes(tab.value) : wait.session === tab.value);
  const waits = awaited.waits.filter(belongs).map(({ id, question, agent, gone, created_at: at }) => {
    return { key: `wait/${id}`, title: question, topic: "", agents: [agent], gone, question: false, at };
  });
  return [...entries, ...waits].sort((a, b) => a.at - b.at);
}

/**
 * Return what the user must do now: take a decision, said in a reply or reported alone, or answer a question. `target`
 * is what to show.
 */
export function decisionsAwaited({ approvals, waits, messages }) {
  return [
    ...approvals.map(({ conversation, reply, agent }) => {
      return { key: `reply ${reply}`, agent, gone: false, session: undefined, target: `message/${conversation}` };
    }),
    ...waits.map(({ id, agent, gone, session }) => {
      return { key: `wait ${id}`, agent, gone, session, target: `wait/${id}` };
    }),
    ...messagesToUser(messages.filter((message) => message.question)),
  ];
}

const messagesToUser = (messages) =>
  messages.map(({ message, agent, conversation }) => {
    return { key: `message ${message}`, agent, gone: false, session: undefined, written: true, target: `message/${conversation}` };
  });

/** Return what is worth a notification: what the user must do, and what was written to them. */
export const worthNotice = (awaited) => [
  ...decisionsAwaited(awaited),
  ...messagesToUser(awaited.messages.filter((message) => !message.question)),
];

/** Count the sessions that wait for the user: one of them can do it in two ways. */
export const sessionsAwaiting = (decisions, agents) =>
  new Set(decisions.map(({ agent, session }) => session ?? sessionOf(agent, agents))).size;

/** Return the decisions that were not there before; `known` is null when the page opens. */
export function newDecisions(known, decisions) {
  return known === null ? [] : decisions.filter((decision) => !known.has(decision.key));
}

// Writing

/** Return the name under which a session now works, or null if the bus no longer knows it. */
function currentId(id, { agents, sessions }) {
  if (!agents[id]) return null;
  return sessions.find((session) => agents[session.id].session === agents[id].session)?.id ?? id;
}

/** Return the sessions that a message to a group reaches. */
export const reached = (group, { sessions }) =>
  sessions.filter((session) => session.reachable && (group === "all" || session.topics.includes(group.slice(1))));

/** Return the recipient of a new message that fits a tab, or "": writing to everyone must be a choice. */
export function recipientOf(tab, data) {
  if (tab.kind === "topic") return data.topics.some((topic) => topic.name === tab.value) ? `#${tab.value}` : "";
  return data.sessions.find((session) => data.agents[session.id].session === tab.value)?.id ?? "";
}

/**
 * Return to whom the user can reply in a conversation: { choices, proposed }. The last agent that wrote is proposed, or
 * the group when nobody has answered yet.
 */
export function replyChoices({ messages }, data) {
  const choices = new Set();
  let proposed = "";
  for (const { from, to } of messages) {
    for (const id of [to, from]) {
      const choice = id === USER ? null : isGroup(id) ? id : currentId(id, data);
      if (choice) choices.add(choice);
    }
    const writer = from === USER ? null : currentId(from, data);
    if (writer) proposed = writer;
  }
  return { choices: [...choices], proposed: proposed || ([...choices][0] ?? "") };
}

/** Return { message, answers }: which message a reply to someone follows, and whether it answers their question. */
export function replyTarget({ messages, questions }, to, { agents }) {
  const wrote = (id) => !isGroup(to) && sessionOf(id, agents) === sessionOf(to, agents);
  const question = questions.filter(({ agent }) => wrote(agent)).at(-1);
  const last = messages.filter(({ from }) => wrote(from)).at(-1) ?? messages.at(-1);
  return { message: question?.message ?? last.id, answers: question !== undefined };
}

/** Whether the user can mark this message as settled: an open question of theirs that a session received, in an
 * active conversation. */
export function canSettle({ from, expects_reply, status }, archived) {
  return from === USER && Boolean(expects_reply) && !["closed", "nobody"].includes(status.state) && !archived;
}

/** Return the key of the text that says what a recipient did with a message. */
export function readingKey(message, { agent_id, read, reply }) {
  if (agent_id === USER) return reply ? "youAnswered" : read ? "youRead" : "youUnread";
  if (reply) return reply === "answered" ? "personAnswered" : "personNeedsUser";
  if (!read) return message.from === USER && message.status.state === "closed" ? "personSettledUnread" : "personUnread";
  return message.expects_reply ? "personRead" : "personReadOnly";
}

/** Return to whom the user can send again a message of theirs that nobody read, or "". */
export function resendTo({ id, from, to, undelivered }, messages, data) {
  if (from !== USER || !undelivered) return "";
  const current = (target) => (isGroup(target) ? target : currentId(target, data));
  const recipient = current(to);
  const again = messages.some((other) => other.id > id && other.from === USER && current(other.to) === recipient);
  return again ? "" : (recipient ?? "");
}

/**
 * Say when a message will be read, and what `wake` would do, if it can do something: { text, wake, background }. In the
 * background, the open window of a session does not show the exchange.
 */
export function delivery(to, data, t) {
  const inBackground = (session) => ["claude", "copilot-cli"].includes(data.agents[session.id].client);
  if (isGroup(to)) {
    const found = reached(to, data);
    const idle = found.filter((session) => session.wake === "group");
    const text = found.length ? t("received", { n: found.length }) : t("receivedByNobody");
    return { text, wake: idle.length ? t("wakeGroup", { n: idle.length }) : "", background: idle.some(inBackground) };
  }
  const session = data.sessions.find(({ id }) => id === to);
  const keys = { working: "readWorking", watching: "readWatching", unreported: "readUnreported", idle: "readIdle", client_open: "readClientOpen", offline: "readAway" };
  const key = session?.reachable ? keys[session.state] : "readOffline";
  return { text: t(key), wake: session?.wake ? t("wakeSession") : "", background: Boolean(session?.wake) && inBackground(session) };
}

// Addresses: #all, #topic/wiki, #session/…, then what is open in this tab: /message/12, /wait/3 or /new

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
  return { tab, open: /^((message|wait)\/\d+|new)$/.test(open) ? open : null };
}
