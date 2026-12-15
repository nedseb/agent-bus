# Design

## Context

- `topics.recipients` gives the sessions that a message to a topic or to every session reaches; `snapshot_recipients`
  stores them in `message_recipients` when it is sent, for every session too.
- `db._ADDRESSED` delivers a message to every session to any session registered before it was sent, without looking at
  the stored recipients. `message_absent` (1.17.0) was added to keep the absent sessions out of the questions of the user only.
- `requests.message_status` counts only the stored recipients. `topics.note_absence` counts only messages to topics.
- `web/logic.js` computes again who a message will reach.

## Goals / Non-Goals

**Goals:** one rule for who receives a message to a group, read by the inbox, the state of requests, the missed messages
and the page.

**Non-Goals:** changing who receives a direct message; delivering a message to a session that arrives after it was sent.

## Decisions

### 1. The stored recipients decide

The inbox reads `message_recipients` for messages to every session as for topics. The rule of `_ADDRESSED` that compares
the date of the first contact goes. Messages to every session sent by a session to itself are already left out when they
are stored.

*Alternative: keep the rule by date and exclude `message_absent`.* It keeps two rules that must agree, which is how the bug
came.

### 2. Absent sessions are stored for every message to a group

`snapshot_absent` runs for every message to a topic or to every session. The page shows them under the questions of the
user and under the requests of agents to a group; under an announcement, they stay in the details.

### 3. Missed messages to every session

`note_absence` counts the messages to every session that have the returning session in `message_absent`, beside those
of its topics, and says them as "to every session". Older messages, sent before this version, have no absent sessions:
they are not counted.

### 4. Replies from outside, and requests that nobody received

`message_status` counts only stored recipients, as today. A request with no recipient gets the state `nobody`, shown as
"Nobody received it" on the page and in `bus_history`; nobody is waited for, so it is not in progress.

## Risks / Trade-offs

- [An agent counted on receiving, when it comes back, what was said to every session while it was away] → it is told how
  many messages it missed, and `bus_history` shows them.
- [Clients of an older version read the state `nobody`] → they show it as it is; it replaces a state that was wrong.

## Migration Plan

Nothing to migrate: messages to every session already have their stored recipients since topics exist (1.2). Going back
gives the old rule again.
