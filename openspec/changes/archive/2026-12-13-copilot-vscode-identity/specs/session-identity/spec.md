# session-identity Specification

## MODIFIED Requirements

### Requirement: A tool call carries the name of its conversation
When a client says which conversation calls a tool, the call SHALL use the name of this conversation, whatever the other
conversations of the same program do. What a client says MUST NOT be used for another client. A fixed name in the
configuration SHALL win over every rule.

#### Scenario: Two conversations of one program
- **WHEN** conversations A and B share a program, B ran the last hook, and A sends a message
- **THEN** the message comes from A

#### Scenario: Client started from Claude Code
- **WHEN** Codex runs in a terminal of a Claude Code session
- **THEN** its calls do not use the name of the Claude Code session

#### Scenario: New conversation in the same window
- **WHEN** the user of Claude Code runs `/clear`, and the new conversation runs a hook
- **THEN** its tool calls use the name of the new conversation

#### Scenario: Two Copilot chats in VS Code
- **WHEN** two chats work at the same time, and each one calls a tool
- **THEN** each call uses the name of its own chat

### Requirement: An unknown caller is not taken for another session
When several conversations share a program and the client does not say which one calls, the call SHALL use the plain name
of the client, MUST say so to the agent, and MUST NOT choose a name. When Copilot in VS
Code does not name its conversation, the call SHALL use the one that ran the last hook.

#### Scenario: No marker
- **WHEN** two Codex conversations share a program and a call does not name its conversation
- **THEN** the message comes from `codex@<host>`, and the result says that the session is not known

#### Scenario: One conversation
- **WHEN** only one conversation ran a hook in the program
- **THEN** a call without a marker uses its name
