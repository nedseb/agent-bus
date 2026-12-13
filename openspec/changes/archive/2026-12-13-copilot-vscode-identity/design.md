# Design

## Context

Observed in VS Code 1.150.0 with two chats open at the same time: each chat had its own tool server, started by the one
`copilot-runtime` process, with its own `COPILOT_AGENT_SESSION_ID`. This identifier was the one that the hooks of the
chat report. When the user went back to the first chat and wrote in it, its server was started again with the same identifier.

## Decisions

### 1. The environment comes before the last hook

For Claude Code and Copilot CLI, the last hook comes first: one process has one conversation at a time, and `/clear`
changes it. In VS Code all the chats share one process, so the last hook can be the one of another chat.

### 2. The last hook stays as a fallback

It is used when the variable is missing, as an older version of VS Code could do.
