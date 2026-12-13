# Proposal

Issue [#77](https://github.com/nedseb/agent-bus/issues/77).

## Why

Two Copilot chats that work at the same time in VS Code can write under each other's name. The bus uses the chat that
ran the last hook, because no marker was known for this client. There is one.

## What Changes

- A tool call of Copilot in VS Code carries the name of its chat.

## Capabilities

### Modified Capabilities

- `session-identity`: the conversation of a tool call of Copilot in VS Code.

## Impact

- **Open chats**: they follow the new rule when VS Code starts their tool server again.
