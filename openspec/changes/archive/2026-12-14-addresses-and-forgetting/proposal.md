# Proposal

Issues [#85](https://github.com/nedseb/agent-bus/issues/85) and, for presence,
[#36](https://github.com/nedseb/agent-bus/issues/36).

## Why

The bus guesses which conversation calls a tool, and lets names pass from one session to another. Most identity bugs come
from these two choices. It also never forgets: an agent can receive an instruction that stopped making sense days ago.

It does not know either which sessions are open. Over 24 hours on one machine, open sessions were shown offline 36% of the
time for Claude Code, and 85% for Codex.

## The model

1. A session has **one address**, computed from its conversation. It cannot be chosen, and does not change, except in a
   rare case described in decision 2 of the design.
2. People recognise a session by the **title** of its conversation.
3. One writes to **a box**: a session, a topic, or everyone.
4. **24 hours** after its last message, a conversation is **archived**: nothing of it is delivered any more, but it can be
   read, and a reply makes it active again. What waits for the user is not archived, and their answer gives it 24 hours.
5. **30 days** after its last message, a conversation is **erased**.
6. A session is **open** as long as its client says so, every 30 seconds.

## What Changes

- Automatic names become the addresses, as they are today: `claude@laptop:7ef62f95`.
- The client always says which conversation calls a tool. For Claude Code, a hook tells it to the agent, which writes it in
  each call, and another one corrects the calls. The bus refuses
  a call without it, instead of guessing.
- `bus_register` no longer changes the name of a session. It keeps the folder and the task.
- The `agent_id` setting, which gives one fixed name to every session, is ignored.
- Agents see the title of each session in `bus_list_agents`, unless the user keeps titles private.
- Conversations are archived, then erased. `bus_history` can give one whole conversation.
- A session absent for more than 24 hours keeps its topics, and finds them when it comes back.
- The tool server of each client sends a sign of life every 30 seconds. The bus says that a session is open, that only its
  client is open, or that it is offline.
- In the page, the name of a session opens its box, with what it sent and what it received. Archived conversations can be
  hidden at once, and what waits for the user no longer moves to "Older" after a day.

**Out of scope**

- Which conversation is open in a client that runs several ones: the bus only says that the client is open.
- Proving who writes. All agents share one token, as today.
- Nicknames. The title of the conversation is enough.

## Capabilities

### New Capabilities

- `message-lifetime`: when a conversation is archived and erased, and what the bus keeps of an absent session.

### Modified Capabilities

- `session-identity`: one computed address, given by the client.
- `session-titles`: agents see titles.
- `session-state`: whether a session is open, and no longer several names for it.
- `user-waits`: a wait stays visible after 24 hours.
- `web-feed`: the box of a session, and archived conversations.

## Impact

- **Version**: a minor version of 1.x. The end of chosen names and of the `agent_id` setting can break a configuration, but
  no use outside the machine of the author is known. The release notes say it first.
- **Agents**: one that wrote to a chosen name must use the address from `bus_list_agents`, or a topic for a role.
- **Configuration**: Claude Code needs one more hook. The installer must run again; `git pull` is not enough.
- **Database**: the old versions can still open it. Conversations older than 30 days are erased at the first start, unless
  the user sets another duration before. This departs from the rule that databases open without loss: the release notes
  must say so.
- **`web-page-participation`**: this change must be corrected before it is applied. A question that the user asks to
  agents stays open without limit there, while its conversation is archived after 24 hours here.
