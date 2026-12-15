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

`GET /web/recipients?to=…` returns the recipients, each with its session key, those that can be woken, and the reason
for each of the others. They come from the rule used when the message is sent: `topics.recipients` for a topic or
everyone, `address.find_recipient` for one session, with `reply_to` and the same refusal of an ambiguous name. The list
announced is the list stored, unless a session changes state in between. The page sends back with the question the
session keys of the sessions announced as wakeable, never the others; a short address alone could name another session
by then. The server keeps the keys that are among the recipients it stores, and wakes those it still finds wakeable,
never others. The number on the "Ask" button comes from the same answer, and so does "nobody will receive it".

The page no longer computes who a message reaches or who can be woken: `reached` and `delivery` leave `web/logic.js`,
which shows what the server answers. Its rule could differ from the server's, as it did before `group-recipients`.

The server remembers in memory when each machine last asked for work for each kind of client, from the `client_type`
that `/api/wake/pending` receives. After a restart it knows again within seconds. The extension of Copilot in VS Code
asks too, but only for itself: its contact says nothing of the wake daemon, which wakes Claude Code, Codex and Copilot
CLI. A session is
wakeable under the rule that exists (`SessionState.wake`: idle, or interrupted during its work, without a watcher,
within 24 hours), if the bus knows the identifier that resumes its conversation, and, for the clients that the wake
daemon wakes, if the daemon of its machine asked for its kind of client in the last minute. Copilot in VS Code is woken
by its extension, for a direct message only, and only while a window of VS Code is open: the page says that it may be
woken, not that it will be.

Whether the window of a session is open does not decide. Claude Code and Copilot CLI answer in the background, in a
separate process: the page says so beside such a session, open window or not, as it already does. Codex runs the turn in
the program that holds its conversation.
The limit stays 24 hours without contact. The reasons are: at work, listening, client that cannot be woken, client
woken only for a direct message, no identifier to resume its conversation, no wake daemon on its machine, absent. The
limit of three simultaneous wake-ups does not change; claims and retries change only as decision 4 says.

### 4. A reminder is a second delivery, not a second message

`POST /web/remind` takes a question and the session keys announced. It starts from the recipients stored when the
question was sent and from their replies now, never from the members of the topic today. It concerns those that have
not read the question and, when everyone must answer, those that read it without replying.

Each reminder is a delivery of its own: a row of `message_reminders` with its own number, the question, the session
and whether the user asked to wake it. There is at most one per question and session: a new reminder replaces the one
that waits. The same message cannot be delivered twice: the bus leaves out what a session already read, a wake daemon
cannot claim a message already read, and the extension of Copilot in VS Code wakes once for a message number.

The queries of `lifetime.Reading` read the reminders that are due beside the messages: the inbox, the hook, the
watcher and the wake-ups deliver the question once, with `reminder` set, and `format.py` adds "Reminder" to its text.
For a session that has not read the question, the reminder replaces its delivery: the question is not shown twice.
`/api/wake/pending` gives a wake daemon only the reminders that the user asked to wake, in a field of their own. The
daemon claims a reminder by its number, through routes of their own, with an expiry as for a message, and releases it
on failure; a single conditional update takes it, so two daemons cannot both deliver it. Its attempts are counted per
reminder number: a reminder gives new attempts to a session whose daemon gave up waking it for the question.

A reminder travels under the number of its question, so every client acknowledges it as it acknowledges a message:
the hook of Copilot, the inbox tool, and the hook that confirms at its next turn what a Codex wake-up reserved.
Acknowledging the question for a session, plain or reserved, records its read receipt if there was none and removes the
reminder of this session, and only of this session: a prompt copied into another conversation confirms nothing.

`/api/wake/pending` lists reminders only to a wake daemon that says that it handles them; for the other daemons, and
for Copilot in VS Code, whose extension would ignore a number it has already used, the session gets the reminder at
its next turn, and the page says so. The read receipt stays, so the state in the page does not go backwards. Deleting
the receipt would have been simpler, but would show "Not read yet" for a message that was read.

The server refuses a reminder of the same question within a minute, against double clicks. It also refuses one for a
question that the user settled, for one that nobody received, which has no recipient to remind, and for a question
that is no longer delivered (`Reading.delivered`, which does not look at
`closed_at`): there, the page offers to send the question again, as it already does when nobody read it. This is
decided for each message, not for the conversation, because a late reply opens the conversation again without its old
messages. A recipient that already replied, even to say that it waits for its own user, is left out of the reminder;
the others are reminded.

The same checks are made again, in the same transaction, when a reminder is claimed or delivered: a reminder that is
waiting is dropped when its recipient replies, when the user settles the question, or when the question is no longer
delivered. The ordinary claim of a message gets the check of a question settled by the user, since today it still
takes a question settled after the wake daemon selected it.

The rows of `message_reminders` follow a session like the other rows of a session: `topics.identify` moves them to its
new key, and `lifetime.erase` removes them when the bus forgets the session.

### 5. Telling a session that it was placed or removed

Table `topic_notices`, one row per session and topic, replaced by each change and removed once told, like
`missed_notices`, or when the bus forgets the session; `topics.identify` moves them like the other rows of a session. The hook and the inbox tool show it; the watcher ignores it, since it would wake the session. Giving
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
- [A client of version 1.2 shows a reminder without the word "Reminder"] → It still presents the question once, and
  acknowledges it as a message.

## Migration Plan

Added tables only (`message_reminders`, `topic_notices`; `message_absent` already exists). Going back leaves them
unused, and messages of the user remain ordinary messages. A wake daemon of an older version does not say that it
handles reminders, so it is never given one.
