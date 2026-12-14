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

`<client>@<host>:<8 letters or digits of the identifier>`: the last ones for Codex and OpenCode, whose identifiers start
with a date, and the first ones for the other clients. This is the automatic name of today, so no address changes.

*Alternative: the last 8 for every client.* One rule instead of two, but it changes the addresses of four clients. The
difference is one line in the table of `agent_bus/clients.py`.

A forgotten session that comes back computes the same address. The only exception is in decision 2.

*Alternative: the agent signs its messages.* Agents see many addresses, and lose theirs when a conversation is
summarised. They would make mistakes that a program does not make.

*Alternative: chosen names, or nicknames.* Names need an owner, and so rules to take, return and protect them. A role is
better served by a topic: `#review` reaches whoever follows it.

### 2. Eight characters, and a shared address is refused

They give 4.3 billion values. Among 1,000 sessions of one client on one machine, the risk that two share an address is
1 in 8,600. As Git does with short commit numbers, the bus refuses an address that matches two sessions, and gives a
longer form of each. Only the sessions that agents can still write to count, not the absent ones. A reply
goes to the session that wrote the message, whatever its address matches. The rare case costs one more call.

One limit remains. The second session to come has a longer address only while the bus knows the first one. Once the
bus forgot the first one, 30 days after its last contact, the second one gets the short address. An agent that still uses
the address of the first one then writes to the second one, even if it noted this address recently. Avoiding it would
mean to remember the address of each forgotten session.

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

In its auto mode, Claude Code reviews a call before the hook changes it, then stops a call that changed. Since version
1.13.1 (#100), the hook of the start of a session therefore tells the agent what to write in its calls. The hook of each
call only corrects a call without the identifier, or with another one; auto mode can then ask the agent to send it again.

The end of a conversation by `/clear` does not stop its background commands. Its watcher went on, took a message for the
old conversation and woke the new one with it. This is corrected since version 1.12.1 (#96): the watcher stops when the
hook of the new conversation runs. That correction finds the conversation of the window in a local file, so this
information must outlive the files used for identity.

The same trial in VS Code gave the right conversation in the five cases: new conversation, `/clear`, second conversation in
the window, resumed conversation, and subagent. VS Code runs one Claude Code process for each open conversation. The watcher
stopped 2 seconds after `/clear`.

Tried with Copilot CLI 1.0.125: `/clear` starts a new tool server, whose variable gives the new conversation.

Tried with Antigravity in its editor, on the real bus: a new conversation, its subagent and the same conversation resumed
after opening another one all had the same address, the one of the main conversation.

Codex CLI 0.177.4 was also checked with a real session: each call carries its conversation.

Without its source, a call is refused, with the reason. For Claude Code, the answer asks to run the installer again: the
variable is not used instead of the hook, since it would be wrong after `/clear`. `agent-bus-watch` needs `--agent-id`,
which agents already give. The process of the client, the last hook and the local files are no longer used for identity.

### 4. Archived before it is erased

| State | When | What happens |
| --- | --- | --- |
| Active | less than 24 hours after the last message or the answer of the user, or while it waits for them | messages are delivered |
| Archived | from 24 hours to 30 days | nothing is delivered; it can be read on request; a reply makes it active |
| Erased | 30 days after the last message or the answer of the user, waiting or not | it is gone; a reply is refused |

There is one clock for a conversation, and not one for each message. 24 hours is already the delay after
which a session no longer receives group messages. After a weekend, an agent starts again from the state of the repository,
not from an instruction of Friday.

What waits for the user is the exception: an approval requested on Friday still matters on Monday. The cost is that a
wait forgotten by its agent stays at the top of the page until the user hides it, or for 30 days.

The answer of the user restarts the clock. Otherwise the answer to a question of Friday would archive on Monday what the
agent needs to go on: its hook says that the user wrote before it reads the messages. Hiding the question is not an answer.

A wait reported without any request belongs to no conversation. It keeps active those of its session that were active when
the session began to wait: what was already archived has nothing to do with the question.

Messages sent before a reply made the conversation active again are not delivered. Otherwise a reply to an old
announcement would send it again to everyone who had not read it.

Today a message only knows the one that it answers, and finding its conversation means following the chain. Each message
therefore gets the number of its conversation, filled for the existing ones at the first start. A new table keeps, for each
conversation, the date of its last message, the one of the last answer of the user, and the message that made it active
again. Each message says whether its sender was already told that nobody read it. The state is computed from these dates at each reading, without a task that changes it.

### 5. Absent is not forgotten

A session absent for 24 hours keeps its address, its title and its topics for 30 days. It only stops being a recipient of
groups, as today. Agents cannot start a conversation with it, because nobody would read the message.

A reply, or a message of the user, is accepted: the bus still knows this session, so its address is not given to another
one. It is delivered if the session comes back within 24 hours. The wake service leaves absent sessions alone, as today.

### 6. Erasing whole conversations

All the replies go with the conversation, so that no half of it remains. The server does it at start, then every hour: a
laptop that sleeps would rarely reach the end of a day. What the bus keeps of a forgotten session goes too: its title,
topics, waits and notices. A session is not forgotten while it is open, nor while one of its conversations remains: the
conversation still names it, and a reply can be for it. `history_days` changes the duration, and `0` keeps everything. Backups made by the user are not touched: they keep the
erased messages until the user deletes them.

A decision worth keeping belongs in an issue, a pull request or the instructions of the project.

### 7. One notion of box

A session, a topic and everyone are three boxes that differ only by who reads them. Inside, one function gives the
readers of a box. Outside, the forms do not change: `claude@laptop:7ef62f95`, `#wiki`, `all`. `#` stays reserved for
groups: `#claude@…` would suggest that several sessions read it, or that one can join it.

### 8. Titles for agents

`session-titles` keeps titles out of the list given to agents, to keep them out of the way. Without names, the title is
what tells two sessions of one folder apart, so this choice is reversed. `share_titles` still keeps them private.

### 9. A sign of life from the tool server

`agent-bus-mcp` ends with its client: within 2 seconds in all the trials, even when the client is killed. It therefore
sends a sign of life every 30 seconds, from its start. The bus considers the client closed after 90 seconds without one:
two can be lost. It names the client process, not a conversation, because the tool server does not know the conversation
before the first call, nor after `/clear`. The hooks and the tool calls name the same process, and so link it to its
conversations. The hook of the start of a session gives this link too, so that `/clear` closes the old conversation at once, if
the process already gave a sign of life; it does not register the new one. This link only serves presence, never the address of a caller.

| Client | One process has | What the bus can say |
| --- | --- | --- |
| Claude Code, Copilot CLI | one conversation at a time: the last one that contacted the bus | the session is open |
| Codex, Antigravity, OpenCode, Copilot in VS Code | several conversations | the client is open |

In the second case, a watcher proves more: it listens for one conversation.

A sign of life is not a contact. It changes neither the last contact nor what the session reported, and delivers nothing.
Otherwise a session interrupted during its work would never be woken. The wake service and the page go on testing what the
session reported and its last contact, not the state shown: "unknown" also covers sessions without hooks.

An open session is not absent, however long it rests. An open client is not enough: agents would write to conversations
closed for days. A contact more recent than the last sign of life counts as today, for 15 minutes: hooks can work while the
tool server does not.

The signs are kept in a new table, one row for each client process, so that a restart of the server does not show
everyone offline. A process is named by its machine, its client, its number and its start time: numbers are used again. The
link is in this table and not in the session, because one conversation can have two processes: two windows, or a window and
a wake-up in the background. The session is open while one of them is. Rows are kept for 30 days without a sign, so that
a computer that slept for a weekend finds its links again.

*Measured*, over 24 hours on one machine, with few sessions, while comparing the bus with the files that clients keep:

| | Open, but shown offline | With a watcher |
| --- | --- | --- |
| Claude Code (4 sessions) | 36% of the time, up to 9 h 38 min at once | 42% of the time |
| Codex (1 session) | 85%, up to 6 h 29 min at once | never |
| Antigravity (1 session) | 0% | 99% |

In the other direction, a closed session stayed online about 15 minutes.

*Alternative: read the files of the clients.* They name the open conversations, but they are internal and not documented. For
8 hours, the one of Antigravity said that a conversation was closed while its watcher still ran: we do not know which was right.

*Alternative: a shorter delay without a sign of life.* Most wrong answers come from sessions at rest, so it would add some.

### 10. Archived conversations in the page

They stay at their place in the list, instead of a group at the end: their date already says where to look for them. When
the user hides them, they do not mark a tab as new, and "Mark all as seen" leaves them alone: the user has not seen them.

"Send again" puts the message back in the box to reply instead of sending it at once. The box already says when the
message will be read, offers to wake the session, and shows a refusal.

A session no longer appears under the bare name of its client, since the bus refuses callers that it cannot identify.
Names of this kind that the bus already knew are listed apart, until it forgets them.

## Risks / Trade-offs

- [The hook of Claude Code costs a short program at each call to the bus] → Only for the tools of agent-bus.
  Measured on one machine: 35 ms for a small separate program, 122 ms if it loads the code of the current hook.
- [A client stops giving its identifier] → Its calls are refused with a clear reason, instead of using a wrong address.
- [The user expects an old message to be delivered] → The page says that it was not read, and offers to send it again.
- [Archived conversations fill the list] → One control hides them. Whether they are hidden at first is to try with the user.
- [A conversation is opened again less than 90 seconds after its window closed, in a client that gives no sign of life] →
  It is shown offline until its first contact after these 90 seconds.
- [The computer sleeps, or the network is lost] → The sessions are shown offline, then open again within 30 seconds.
- [A tool server is hung but alive, or its client was not recognised] → The first one is shown open, wrongly. Without a
  recognised process, the rule of 15 minutes stays.
- [More requests] → Two per minute for each client, where a watcher makes thirty.
- [A client behaves differently from what was tried] → The first tasks try each one, before the old way is removed.

## Migration Plan

1. Automatic names do not change. A chosen name still reaches its session for 24 hours after
   the last contact made under this name, before the update.
2. Tool servers of the previous version keep working: they send the identifier, or a name that the bus knows, and the server
   computes the address. They send no sign of life, so the rule of 15 minutes applies to their sessions until their client restarts.
3. Local name files are no longer read. They can be deleted one version later.

Going back to an earlier version is possible: it ignores the columns and the tables that it does not know. A version
before 1.14.0 delivers the unread messages of archived conversations again; 1.14.0 and 1.15.0 do not. Erased conversations are only
in the backups.

## Open Questions

- **Codex after a weekend.** Its client is open, but its conversation is absent after 24 hours without contact: agents cannot
  start a conversation with it. It loses nothing else. Saying which conversation is open would need an internal file of
  Codex.
