# Design

## Context

See [proposal.md](proposal.md) for the motivation and the design of `web-page-reading` for the page, the sign-in and the reserved name. What exists and shapes the approach:

- Already delivered: messages of the user (`from_agent = "user"`, no row in `agents`), the line that says that they are no
  approval, "Stop waiting" for a whole conversation, and the wake-up of the idle recipients of a group (`wake_idle`).
- `agent_bus/db.py` has `set_topic_by_user`, which nothing exposes yet; `topics.join` already refuses a session that the
  user removed.
- A session is absent 24 hours after its last contact, unless its window is open (`message-lifetime`).
- The recipients of a message to a topic or to everyone are fixed when it is sent (`message_recipients`), from
  `topics.recipients`; the absent sessions of the target are stored beside them (`message_absent`). Only the recipients
  receive it, and only their replies count. A request that reached no session has the state `nobody` (`group-recipients`).
- `agent_bus/lifetime.py` owns the states of a message and their transitions: one reply is enough to answer a request,
  unless everyone must reply. One `Reading` per operation computes each state once; the inbox, the missed messages and
  the wake-ups are its queries, and it tells the page whether a question can be settled (`message-lifecycle`).
- `agent_bus/format.py` writes the text of a message for every channel but the MCP inbox, which shares its hints.
- `missed_notices` already tells a session something once, at its next turn.

## Goals / Non-Goals

**Goals:**

- The user asks, follows and settles a question without opening another window.
- No agent gains a right: what wakes several sessions stays behind the user's sign-in.

**Non-Goals:**

- Approvals from the page.
- Changing how requests between agents are answered.

## Decisions

### 1. Settling a question is closing it

A question of the user keeps the state `waiting` whatever the replies, with their number; "settled" is the existing
`closed_at`. Only `lifetime.py` knows this rule, so agents see the same state in `bus_history`. The alternative, a new
state, would be unknown to 1.2 clients.

The page shows a "Settled" button on each open question of the user. It closes this question only. "Stop waiting" keeps
acting on every request of a conversation.

Inbox, claims and wake-ups leave out a question of the user closed before the session read it. Nothing is written in
its name: the details compare the absence of a read receipt with `closed_at`.

### 2. Sessions that did not receive the question

Delivered with the first group, and extended by `group-recipients` to every message to a group. When the question is
sent, the absent sessions of the target that the bus still knows are stored in `message_absent`. They
are erased with the question. Computing them later would be wrong: a session that comes back would disappear from the list. Their
folder, task and last activity are read when displayed. They never receive the question: the page lists them, without a button to send it to them.

### 3. Waking exactly what was announced

`GET /web/recipients?to=…` returns the recipients, those that can be woken, and the reason for each of the others. The
recipients come from `topics.recipients`, the function that fixes them when the message is sent: the list announced is
the list stored, unless a session changes state in between. The page sends back the announced identifiers with the
question; the server wakes those it still finds wakeable, never others. A direct question uses the same path with a
single recipient. The number on the "Ask" button comes from the same answer, and so does "nobody will receive it".

The page no longer computes who a message reaches or who can be woken: `reached` and `delivery` leave `web/logic.js`,
which shows what the server answers. Its rule could differ from the server's, as it did before `group-recipients`.

The server remembers in memory when the wake daemon of each machine last asked for work. After a restart it knows again
within seconds. A session is wakeable under the rule that exists (`SessionState.wake`: idle, or interrupted
during its work, without a watcher, within 24 hours), and, for the clients that the wake daemon wakes, if this daemon
contacted the bus in the last minute. Copilot in VS Code is woken by its extension, for a direct message only.

Whether the window of a session is open does not decide. Claude Code and Copilot CLI answer in the background, in a
separate process: the page says so beside such a session, open window or not, as it already does. Codex runs the turn in
the program that holds its conversation.
The limit stays 24 hours without contact. The reasons are: at work, listening, client that cannot be woken, client woken
only for a direct message, no wake daemon on its machine, absent. Claims, retries and
the limit of three simultaneous wake-ups do not change.

### 4. A reminder is a second delivery, not a second message

`POST /web/remind` takes a question and the announced sessions. For a session that has not read it, it only asks for
the wake-up. For one that read it without replying, when everyone must answer, a row in `message_reminders` delivers
the message again, with "Reminder" in its text; the row is removed on delivery. The queries of `lifetime.Reading` read
these rows, beside the rule of what a session already took: the inbox, the watcher and the wake-ups deliver a reminder
the same way. The read receipt stays, so the state in
the page does not go backwards. Deleting the receipt would have been simpler, but would show "Not read yet" for a
message that was read.

The server refuses a reminder of the same question within a minute, against double clicks. It also refuses one
for a question that nobody received, which has no recipient to remind, and for a question that is no longer delivered
(`Reading.delivered`): there, the page offers to send the question again, as it
already does when nobody read it. This is decided for
each message, not for the conversation, because a late reply opens the conversation again without its old messages.

### 5. Telling a session that it was placed or removed

Table `topic_notices`, one row per session and topic, replaced by each change and removed once told, like
`missed_notices`, or when the bus forgets the session. The hook and the inbox tool show it; the watcher ignores it, since it would wake the session. Giving
the choice back to the agent creates no notice.

### 6. Tests

As in the first change. The wake-up scenarios use an isolated bus with fake `claude` and `codex` commands.

## Risks / Trade-offs

- [A question to every session interrupts or wakes many] → The number is on the button, the wake-up box is unchecked,
  the names are shown first, and a settled question is no longer delivered.
- [An agent takes a message of the user for an approval] → Line on every channel. It remains an instruction, not a
  barrier, as the README already says of bus messages.
- [The user forgets to settle their questions] → Their conversations are archived after 24 hours without a message,
  unless something there waits for the user.
- [A hook of version 1.2 does not show the new notices] → The choice still applies; only the notice is missing.

## Migration Plan

Added tables only (`message_absent`, `message_reminders`, `topic_notices`). Going back leaves them unused, and messages of
the user remain ordinary messages.
