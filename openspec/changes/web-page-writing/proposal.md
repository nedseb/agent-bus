# Proposal

Answers issue [#64](https://github.com/nedseb/agent-bus/issues/64), the first part of
[#31](https://github.com/nedseb/agent-bus/issues/31).

## Why

The page shows who asks what to whom, but the user cannot ask anything ("Who owns this red PR?"), nor answer, without
opening the window of an agent. An agent that writes to the user is refused.

## What Changes

- The user writes to a session, a topic or every session, and replies in any conversation.
- Agents can write to `user`. Their questions are shown first, with what waits for an approval.
- The page says when the message will be read. A box, unchecked by default, wakes idle sessions.
- The user can stop waiting for the replies of a conversation.

**Out of scope**

- Giving an approval from the page: a message from the page is never one.
- Reminders, inactive sessions and the correction of topics: see `web-page-participation`.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `user-participation`: the user writes, replies and stops waiting; agents can write to the user.
- `web-feed`: questions to the user come first, and messages to the user notify.
- `web-access`: the actions of the user need a sign-in.

## Impact

- **Agents**: messages from the user carry a line saying that they are not an approval. The wake-up prompt for Codex,
  which says that the text does not come from the user, changes for these messages.
- **Database**: no change. Clients of earlier versions read the messages of the user, without the added line.
- **Dependencies**: none.
