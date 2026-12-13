# Design

## Context

See [proposal.md](proposal.md) for the motivation. The name `user` is already reserved on every route of the agents.
`AgentBusDB` already has `close_request` and `send_message(wake_idle=True)`, that nothing exposes.

## Goals / Non-Goals

**Goals:**

- The user asks, answers and follows a question without opening another window.
- No agent gains a right: what wakes several sessions stays behind the sign-in of the user.

**Non-Goals:**

- Approvals from the page.
- Another rule for the questions of the user: one reply answers them, unless everyone must reply.

## Decisions

### 1. The user is a correspondent with a fixed session key

Their messages have `from_agent = "user"` and the session key `user`, so that replies, reads and states work without
a special case. The user has no row in `agents`: they are no session, receive nothing sent to a group, and are not in
`bus_list_agents`. A recipient written `User` becomes `user`.

### 2. Seeing a message of an agent reads it

When the page counts a message to the user as seen, it also writes the read receipt that the agent can check. Messages
between agents keep theirs untouched. What the user sends is seen from the start.

### 3. A question to the user is shown like an awaited approval

It is in the same group, the first one, and counts in the title of the tab. The text differs: the user answers here.
Other messages to the user only show as new, and notify.

### 4. The page says when the message will be read

This depends on the state of each session, already in the page: at work, it reads between two steps; with a watcher, it
wakes by itself; idle, it reads at its next turn, unless the wake daemon can wake it. `sessions` gains two fields:
`reachable` (seen in the last 24 hours: a message to a group reaches it) and `wake` (`group`, `direct` or empty). The
extension of VS Code wakes on direct messages only, which is why there are two values.

A wake-up of Claude Code runs in the background: its open window does not show the exchange. So the box stays
unchecked, even for one session.

### 5. Replying

The reply goes by default to the last agent that wrote, and the user can choose another participant, or the group when
the conversation started there. It is attached to the question that this agent asked the user, or else to its last
message. A message to a group is attached to the last message.

### 6. Not an approval

`format.py` adds one line to messages of the user, on every channel. The prompt of Codex says that its text comes from
the page when every message does. Any program that has the shared token, on any machine, can create a sign-in link and write in
their name, as `agent-bus-open` does: this is why an approval still needs the window of the agent.

### 7. Closed questions are not delivered

A question of the user closed before a session read it is left out of the inbox and of wake-ups.

## Risks / Trade-offs

- [A message to every session interrupts many] → No default recipient in the tab "All", and the number is shown.
- [An agent takes a message of the user for an approval] → A line on every channel. It is an instruction, not a barrier.
- [The user asks the bus to send twice after a lost answer] → The text stays in the box, and the page shows the
  message if it did arrive.
