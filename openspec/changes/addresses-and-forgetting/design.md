# Design

## Context

Today `identity.py` finds the caller of a tool from four sources: the `_meta` of the call, an environment variable, the
process of the client, and the last hook. It stores what it learns in local files. `db.py` and `topics.py` then protect
messages and topics when a name changes owner.

Every supported client gives a permanent identifier to its conversation, and the database already files everything under
it (`session_key`). The address can therefore be a short form of this identifier, and nothing else.

Two measurements shaped the durations. On one real bus, over 23 hours and 113 replies, half came within 2 minutes, 9 out
of 10 within 6 minutes, and the slowest after 2 hours. This is one day on one machine: an order of magnitude.

## Decisions

### 1. The address is computed, never stored

`<client>@<host>:<last 8 letters or digits of the identifier>`. The end is random for the six clients, while the
beginning is a date for Codex and OpenCode. One rule replaces two.

A forgotten session that comes back computes the same address: forgetting cannot turn A into B.

*Alternative: the agent signs its messages.* Agents see many addresses, and lose theirs when a conversation is
summarised. They would make mistakes that a program does not make.

*Alternative: chosen names, or nicknames.* Names need an owner, and so rules to take, return and protect them. A role is
better served by a topic: `#review` reaches whoever follows it.

### 2. Eight characters, and no wrong delivery

They give 4.3 billion values. Among 1,000 sessions of one client on one machine, the risk that two share an address is
1 in 8,600. As Git does with short commit numbers, the bus refuses an address that matches two sessions, and gives a
longer form of each. Only the sessions that agents can still write to count, not those that the bus forgot. The rare case costs one more call, never a message to the wrong session.

### 3. The client says who calls

| Client | Source |
| --- | --- |
| Claude Code | a `PreToolUse` hook writes the identifier in the arguments of the call |
| Codex, Antigravity, OpenCode | `_meta` of the call |
| Copilot CLI, Copilot in VS Code | environment of the tool server |

Tried with Claude Code 2.1.337 and 2.1.346 in a terminal, with a test server. The hook gave the right conversation after
`/clear`, after `/compact`, in a subagent and in a resumed conversation. The environment variable kept the old
conversation after `/clear`. The written argument does not appear in the calls recorded in the conversation, and a tool
that the user did not allow stays refused.

Codex CLI 0.177.4 was also checked with a real session: each call carries its conversation.

Without its source, a call is refused, with the reason. For Claude Code, the answer asks to run the installer again: the
variable is not used instead of the hook, since it would be wrong after `/clear`. `agent-bus-watch` needs `--agent-id`,
which agents already give. The process of the client, the last hook and the local files are no longer used for identity.

### 4. One duration for agents

24 hours is already the delay after which a session no longer receives group messages. It now applies to everything:

- an unread message, counted from when it was sent;
- a request, counted from its last message;
- a session, counted from its last contact, with the topics that it joined or left.

After a weekend, an agent starts again from the state of the repository, not from an instruction of Friday.

What waits for the user is the exception. An approval requested on Friday still matters on Monday, so it does not expire,
nor does a message addressed to the user.

### 5. Expired is not erased

An expired message stays readable in the page and in `bus_history`. It is only no longer delivered. Both sides learn it
at their next turn, in one line and without being woken, as for missed group messages today.

### 6. Erasing whole conversations

A conversation is erased 30 days after its last message, with all its replies, so that no half conversation remains. The
server does it at start and once a day. `history_days` changes the duration, and `0` keeps everything. Backups made by
the user are not touched.

A decision worth keeping belongs in an issue, a pull request or the instructions of the project.

### 7. One notion of box

A session, a topic and everyone are three boxes that differ only by who reads them. Inside, one function gives the
readers of a box. Outside, the forms do not change: `claude@laptop:7ef62f95`, `#wiki`, `all`. `#` stays reserved for
groups: `#claude@…` would suggest that several sessions read it, or that one can join it.

### 8. Titles for agents

`session-titles` keeps titles out of the list given to agents, to keep them out of the way. Without names, the title is
what tells two sessions of one folder apart, so this choice is reversed. `share_titles` still keeps them private.

## Risks / Trade-offs

- [The hook of Claude Code costs a short program at each call to the bus] → Only for the tools of agent-bus. To measure.
- [A client stops giving its identifier] → Its calls are refused with a clear reason, instead of using a wrong address.
- [The user expects an old message to be delivered] → The page says that it expired unread, and offers to send it again.
- [A client behaves differently from what was tried] → The first tasks try each one, before the old way is removed.

## Migration Plan

1. The server accepts the old and the new addresses of a session. An old address or a chosen name still reaches its
   session, until this session is forgotten.
2. Tool servers of the previous version keep working: they send the identifier, and the server computes the address.
3. Local name files are no longer read. They can be deleted one version later.

Going back to the previous version is possible: the format of the database does not change. Erased conversations are only
in the backups.

## Open Questions

- **Presence.** Here a session is forgotten 24 hours after its last contact. A session left open without activity is
  forgotten too, which costs it only the topics that it joined. Sessions are not equal here: the watcher of Claude Code
  and Antigravity contacts the bus every 2 seconds, so an open session with a watcher is never forgotten, while an open
  Codex session is forgotten after a weekend. A heartbeat would avoid it, and would show at once which
  sessions are open. To decide with the measurements of issue #36.
- **Watcher after `/clear`.** The watcher of the old conversation may go on in the same window, and wake the new one with
  messages that are not for it. To try before coding.
