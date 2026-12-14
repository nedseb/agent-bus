# Proposal

Issue [#85](https://github.com/nedseb/agent-bus/issues/85). Presence (issue
[#36](https://github.com/nedseb/agent-bus/issues/36)) is prepared here, and decided after its measurements.

## Why

The bus guesses which conversation calls a tool, and lets names pass from one session to another. Most identity bugs come
from these two choices. It also never forgets: an agent can receive an instruction that stopped making sense days ago.

## The model

1. A session has **one address**, computed from its conversation. It never changes and cannot be chosen.
2. People recognise a session by the **title** of its conversation.
3. One writes to **a box**: a session, a topic, or everyone.
4. **24 hours for agents**: an unread message expires, a request stops waiting, and a silent session is forgotten.
5. **30 days for the user**: every conversation can be read, then it is erased.

## What Changes

- The address ends with the last 8 characters of the identifier of the conversation, for every client. The addresses of
  Claude Code, Copilot and Antigravity change once.
- The client always says which conversation calls a tool. For Claude Code, a hook writes it on each call. The bus refuses
  a call without it, instead of guessing.
- **BREAKING**: `bus_register` no longer changes the name of a session. It keeps the folder and the task.
- **BREAKING**: the `agent_id` setting, which gives one fixed name to every session, is ignored.
- Agents see the title of each session in `bus_list_agents`, unless the user keeps titles private.
- Unread messages expire after 24 hours, and their sender is told. Conversations are erased after 30 days.
- In the page, the name of a session opens its box, with what it sent and what it received.

**Out of scope**

- Presence: which sessions are open now. See the open questions of the design.
- Proving who writes. All agents share one token, as today.
- Nicknames. The title of the conversation is enough.

## Capabilities

### New Capabilities

- `message-lifetime`: when a message expires, a session is forgotten and a conversation is erased.

### Modified Capabilities

- `session-identity`: one computed address, given by the client.
- `session-titles`: agents see titles.
- `session-state`: a session no longer has several names.
- `web-feed`: the box of a session.

## Impact

- **Version**: the two breaking changes make the next release 2.0.0.
- **Agents**: one that wrote to a chosen name must use the address from `bus_list_agents`, or a topic for a role.
- **Configuration**: Claude Code needs one more hook. The installer must run again; `git pull` is not enough.
- **Database**: no change of format. Conversations older than 30 days are erased at the first start, unless the user
  sets another duration before. This departs from the rule that databases open without loss: the release notes must say so.
- **`web-page-participation`**: this change must be corrected before it is applied. It keeps the questions of the user open
  without limit, while they expire here.
