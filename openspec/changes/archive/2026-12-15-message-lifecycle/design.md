# Design

## Context

- `requests.message_status` computes the state of a request from its recipients, their reads and their replies.
  `is_waiting` turns it into "still waits"; `lifetime.py`, `conversations.py` and `db.py` call both.
- `lifetime.active` computes which conversations are active, from their dates and from what waits for the user. To know
  what waits for the user, it computes the state of the questions of agents to the user and of the replies that wait
  for an approval. `conversations.every` then computes the state of every open request again.
- `lifetime.DELIVERED` is a fragment of SQL with a parameter `:active`, glued by `db.py` to `_TAKEN` and `_ADDRESSED` in
  three queries: the inbox, the missed messages and the wake-ups. `feed._messages` says the same thing in Python
  (`undelivered`).
- `db.settle`, `db.close_request` and `conversations.close` write `closed_at` each with their own conditions.
- `web/logic.js` decides `canSettle` and `readingKey` from the state it receives.

## Goals / Non-Goals

**Goals:** one place to change a rule of the life of a message; callers that read states, not SQL; no more queries
than today.

**Non-Goals:** renaming tables or columns; moving who receives a message to a group out of `topics.py`; the reports of
`bus_waiting_for_user`, which stay in `user_waits.py`; making the bus faster.

## Decisions

### 1. `lifetime.py` is the module

It takes in `requests.py`, which goes. The name stays: the specification calls this capability `message-lifetime`, and
the tests of the bus already import `lifetime`.

*Alternative: a new module `lifecycle.py` beside them.* It would leave two names for one subject, and the tests would
have to change.

### 2. A reading, shared by one operation

`lifetime.Reading(conn, now)` is created once per operation of the server: an inbox, the page, a history. It computes
the active conversations once, and the state of each request once, when asked. Callers ask it:

- `status(message)`: the state, the counts and the recipients, as `message_status` returns them today;
- `waits(message)`: whether a request still waits for a reply;
- `active(conversation)` and `delivered(message)`;
- what a session may still read: its inbox, what it missed, what must wake it, and what was archived without the
  replies it expected.

The facts for the page, `settleable` and `reading_key`, are plain functions of the module: they need a state, not a
reading.

Today the page computes the state of the questions to the user twice, once in `active` and once in
`conversations.every`; sharing the reading removes that.

*Alternative: functions that each take a connection.* They are what we have; nothing stops two of them from computing
the same state.

### 3. The SQL stays inside

The three queries that look for what a session may still read (inbox, missed messages, wake-ups) become functions of
the module. `_TAKEN` and `DELIVERED`, which say when, are no longer seen outside it; `db.py` calls the functions and
keeps its locks and its connections.

Who receives a message is not the subject of this module: `_FOR_SESSION` and `_ADDRESSED` move to `topics.py`, which
fills `message_recipients`. The module reads them from there, and so does the history of `bus_history`
(`db.list_messages`), which uses `_FOR_SESSION` too.

*Alternative: move all four into `lifetime.py`.* The history would then reach into the lifecycle for a rule of who
receives, or keep its own copy.

### 4. Transitions in the module

Settling a question of the user, closing a request, closing what a conversation waits for, filing a new message,
giving a day to what the user answered, and erasing are functions of the module. `db.py` and `web.py` call them.

### 5. Facts for the page

`feed.py` adds `settleable` to each message and `reading` to each of its recipients: the key of the text that says
what it did, as `readingKey` returns it today. The module computes them, but only `feed.py` puts them in what it
sends: `status` stays as it is, so the keys of the page never reach agents (`bus_history`, the messages archived
without the expected replies). `canSettle` and `readingKey` leave `web/logic.js`, and `web/app.js` reads the facts;
their cases become tests of the module.

### 6. Tests

The tests of the bus, in Python, stay as they are: they are the proof that nothing visible changed. New tests go
through the reading: a state computed once per reading, and `delivered` agreeing with the SQL for a conversation that
is active, archived, or opened again by a reply. The tests of `canSettle` and `readingKey` move from the page to Python.

## Risks / Trade-offs

- [A rule changes on the way] → the tests of the bus do not change, and the page is checked in a browser.
- [More queries, because states are asked for lazily] → the queries of an inbox and of the page are counted on a copy
  of a real base before and after, and written in the pull request.
- [The in-progress change `web-page-participation` names `requests.py`] → its design is updated to name `lifetime.py`.

## Migration Plan

Nothing to migrate: no table changes. The page and the server are installed together, so the page always receives the
new facts. Going back is a revert.
