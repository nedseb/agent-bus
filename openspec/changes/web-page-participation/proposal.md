# Proposal

Answers issue [#31](https://github.com/nedseb/agent-bus/issues/31), second of two changes. It needs
`web-page-reading`, to be released first; what its use teaches may change this
proposal before it is applied.

## Why

The page shows who asks what to whom, but the user cannot ask anything ("Who owns this red PR?") without opening each
agent's window, nor correct the topic of a session.

## What Changes

- The user can ask a question to a session, a topic or every session, and reply to a message.
- A question of the user stays open until they say that it is settled: "Not mine" is a reply, not a solution.
- A box, unchecked by default, wakes the idle recipients. "Remind" does it later, without a duplicate question. The
  page first says which sessions it can wake and which it cannot.
- The page lists the inactive sessions that did not receive a question: the owner of the PR may be one of them.
- The user can close any waiting request, and place a session in a topic or remove it. The agent is told.
- Agents can write to the user. The user is notified of these messages and of the replies to their questions.

**Out of scope**

- Giving an approval or driving a session from the page. A message from the page is never an approval.
- Delivering a question to a session that becomes active after it was sent.
- Waking sessions of clients that the wake daemon does not support.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `user-participation`: asking, replying, settling, reminding, waking and correcting topics; messages to the user.
- `web-feed`: state of the user's questions, inactive sessions, and two more reasons to notify.
- `web-access`: the actions of the user need a sign-in.

## Impact

- **Agents**: messages from the user carry a line saying that they are not an approval. The wake-up prompt for Codex,
  which says that the text does not come from the user, changes for these messages. An agent is told once when the
  user places its session in a topic or removes it.
- **Database**: added tables only. Clients of version 1.2 and later keep working.
- **Dependencies**: none.
