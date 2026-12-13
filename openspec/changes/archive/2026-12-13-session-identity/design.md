# Design

## Context

A hook always receives its conversation. A tool call goes through a server that several conversations can share. The
rules are in one module, `agent_bus/identity.py`.

## Decisions

### 1. What each client says in a tool call

| Client | Where | Checked |
| --- | --- | --- |
| Codex | `_meta.sessionId`, else `_meta.threadId` | Not on a real session: from its public discussions only |
| Antigravity | `_meta["antigravity.google/root_conversation_id"]`, else `conversation_id` | CLI 1.5.30 |
| OpenCode | `_meta["ai.opencode/sessionID"]` | 2.5.1 |
| Claude Code | `CLAUDE_CODE_SESSION_ID` in the environment | Yes |
| Copilot CLI | `COPILOT_AGENT_SESSION_ID` in the environment | 1.0.125 |
| Copilot in VS Code | Nothing known | No |

A marker is only read for its own client: programs started from Claude Code inherit its environment.

### 2. The last hook comes before the environment

After `/clear`, the environment of the tool server still names the previous conversation. The hooks know the new one.
When the process of the client is not found (macOS), the hooks are only known by folder, which several windows can
share: the environment then comes first, and `/clear` is followed after a restart only.

### 3. No guess between several conversations

Writing under the name of another session is worse than writing under the plain name of the client. Hooks still deliver
messages to the right conversation. Such a call cannot choose a name. Copilot in VS Code keeps the last hook, as before,
because it never gives a marker.

### 4. Names are kept by conversation

A chosen name is no longer recognized by its form. The file of the process still holds a name, because the tool servers
of the previous version read it. It also keeps a name chosen before the first hook, which goes to the first
conversation of the process.

### 5. Subagents

Claude Code and Codex give `agent_id` to the hooks of a subagent, with the session of the main conversation. Antigravity
gives `rootConversationId`. Such a hook counts as a contact, so that a long work of subagents does not make the session
look interrupted. It changes neither the messages nor the status: a subagent can continue after the end of the turn.
`agent_type` alone is not enough: a main conversation started with a chosen agent has it too.

## Limits

- A name that another session took while its first owner was away is used by both when the first one is resumed (#59).
