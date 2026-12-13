# Proposal

Issue [#74](https://github.com/nedseb/agent-bus/issues/74).

## Why

The bus remembers one name for each running client program. Codex, Antigravity and OpenCode run several conversations in
one program, so a conversation can write under the name of another, read its inbox, or take the name that it chose. A
chosen name such as `claude@laptop:api` is also replaced by the next hook, and lost when the client restarts.

## What Changes

- A tool call carries the name of the conversation that makes it, when the client says which one.
- When the client does not say it and several conversations are possible, the call uses the plain name of the client,
  and the agent is told.
- A chosen name belongs to one conversation, in any form, and comes back when the conversation is resumed.
- A subagent no longer receives the messages of its main conversation, and is no longer shown as a session.

**Out of scope**: a name taken over by another session ([#59](https://github.com/nedseb/agent-bus/issues/59)).

## Capabilities

### New Capabilities

- `session-identity`: which session a hook or a tool call belongs to, and its name.

## Impact

- **Open sessions**: tool servers that already run keep the previous behavior until their client restarts.
- **Local files**: `names/` in the configuration folder holds the chosen names. Files of ended programs are removed.
- **Copilot in VS Code**: two chats that work at the same time can still be confused.
