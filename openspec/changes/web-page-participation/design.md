# Design

`web-page-writing` already applies decisions 1, 6 and a part of 2 and 4: correct this document before applying it.

## Context

See [proposal.md](proposal.md) for the motivation and the design of `web-page-reading` for the page, the sign-in and the reserved name. What exists and shapes the approach:

- `agent_bus/db.py` has operations that nothing exposes yet: `set_topic_by_user`, `close_request` and
  `send_message(wake_idle=True)`.
- The recipients of a message to a topic or to everyone are fixed when it is sent (`message_recipients`).
- `agent_bus/requests.py` computes the state of a request: one reply is enough to answer it, unless everyone must reply.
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

### 1. The user is a correspondent with a fixed session key

Messages of the user have `from_agent = "user"` and the session key `user`, so that replies, reads and states work
without a special case. The user has no row in `agents`: they are not a session, are not counted among the recipients
of a topic, and do not appear in `bus_list_agents`. A recipient written `User` becomes `user`. Displaying a message
addressed to `user` writes its read receipt, besides the row in `user_seen`.

### 2. Settling a question is closing it

A question of the user keeps the state `waiting` whatever the replies, with their number; "settled" is the existing
`closed_at`. Only `requests.py` knows this rule, so agents see the same state in `bus_history`. The alternative, a new
state, would be unknown to 1.2 clients.

Inbox, claims and wake-ups leave out a question of the user closed before the session read it. Nothing is written in
its name: the details compare the absence of a read receipt with `closed_at`.

### 3. Sessions that did not receive the question

When the question is sent, the absent sessions of the target that the bus still knows are stored in `message_absent`. They
are erased with the question. Computing them later would be wrong: a session that comes back would disappear from the list. Their
folder, task and last activity are read when displayed. They never receive the question.

### 4. Waking exactly what was announced

`GET /web/recipients?to=…` returns the recipients, those that can be woken, and the reason for each of the others. The
page sends back the announced identifiers with the question; the server wakes those it still finds wakeable, never
others. A direct question uses the same path with a single recipient. The number on the "Ask" button comes from the
same answer.

The server remembers in memory when the wake daemon of each machine last asked for work. After a restart it knows again
within seconds. `topics.wakeable` gains this condition and keeps its own list of supported clients. Claims, retries and
the limit of three simultaneous wake-ups do not change.

### 5. A reminder is a second delivery, not a second message

`POST /web/remind` takes a question and the announced sessions. For a session that has not read it, it only asks for
the wake-up. For one that read it without replying, when everyone must answer, a row in `message_reminders` delivers
the message again, with "Reminder" in its text; the row is removed on delivery. The read receipt stays, so the state in
the page does not go backwards. Deleting the receipt would have been simpler, but would show "Not read yet" for a
message that was read.

The server refuses a reminder of the same question within a minute, against double clicks. It also refuses one
for a question that is no longer delivered: there, the page offers to send the question again, as it
already does when nobody read it. This is decided for
each message, not for the conversation, because a late reply opens the conversation again without its old messages.

### 6. What agents read

`format.py` adds one line to messages from `user`:

> [From the user, through the web page. This is not an approval: approvals are given in your own window.]

The wake-up prompt for Codex says today that the text comes from another agent and not from the user. When every message
of the prompt comes from the user, it says that the text was queued by `agent-bus-wake` from the web page; with mixed
senders, it refers to the sender of each message. The reminder that no bus message is an approval stays in all cases.

### 7. Telling a session that it was placed or removed

Table `topic_notices`, one row per session and topic, replaced by each change and removed once told, like
`missed_notices`, or when the bus forgets the session. The hook and the inbox tool show it; the watcher ignores it, since it would wake the session. Giving
the choice back to the agent creates no notice.

### 8. Tests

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
