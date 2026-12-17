# Proposal

Answers the rest of issue [#31](https://github.com/nedseb/agent-bus/issues/31), after `web-page-writing`. Read again with the
user on 2026-12-15, after addresses, archiving and presence were delivered.

## Why

The user can write from the page, but not bring back a question that a session forgot, know which absent sessions did
not receive it, nor correct the topic of a session.

## What Changes

- A question of the user stays open until they mark it as settled, or until its conversation is archived: "Not mine" is
  a reply, not a solution. Each question has its own "Settled" button; "Stop waiting" still acts on a whole conversation.
- Before a question is sent, the page says which sessions it can wake and which it cannot, with the reason. It wakes only
  those. A session whose window is closed can be woken: it answers in the background, and the page says so.
- "Remind" presents a question again, without a duplicate, to the same kind of list.
- The page lists the absent sessions that did not receive a question: the owner of the PR may be one of them.
- The user can place a session in a topic or remove it. The agent is told.

Three deliveries, in this order: questions that stay open and absent sessions; waking and reminding; topics.

**Out of scope**

- Giving an approval or driving a session from the page. A message from the page is never an approval.
- Delivering a question to a session that becomes active after it was sent.
- Waking sessions of clients that the wake daemon does not support.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `user-participation`: settling, reminding and correcting topics.
- `web-feed`: state of the user's questions and absent sessions.
- `web-access`: these actions need a sign-in.

## Impact

- **Agents**: an agent is told once when the user places its session in a topic or removes it.
- **Database**: added tables only. Clients of version 1.2 and later keep working.
- **Dependencies**: none.
