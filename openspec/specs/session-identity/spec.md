# session-identity Specification

## Purpose

Which session a hook or a tool call belongs to, and the name that it carries, when several conversations share one
program.

## Requirements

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

### Requirement: An unknown caller is not taken for another session
When several conversations share a program and the client does not say which one calls, the call SHALL use the plain name
of the client, MUST say so to the agent, and MUST NOT choose a name. Copilot in VS Code SHALL use the conversation that
ran the last hook.

#### Scenario: No marker
- **WHEN** two Codex conversations share a program and a call does not name its conversation
- **THEN** the message comes from `codex@<host>`, and the result says that the session is not known

#### Scenario: One conversation
- **WHEN** only one conversation ran a hook in the program
- **THEN** a call without a marker uses its name

### Requirement: A chosen name belongs to one conversation
A name chosen with `bus_register` SHALL be used by the hooks and the tool calls of its conversation only, whatever its
form. It MUST survive a restart of the client. A name chosen before the conversation is known SHALL go to the first
conversation of the program.

#### Scenario: Another conversation of the program
- **WHEN** A chose the name `reviewer` and B runs a hook
- **THEN** B keeps its own name, and the messages to `reviewer` wait for A

#### Scenario: Resumed conversation
- **WHEN** a conversation that chose a name is resumed after a restart or after `/clear`
- **THEN** it has this name again

### Requirement: A subagent has no session
A hook run by a subagent SHALL count as a contact of the main conversation. It MUST NOT deliver messages, change the
status of the session, or create a session. This applies to Claude Code, Codex and Antigravity.

#### Scenario: Message during the work of a subagent
- **WHEN** a message waits for a session while its subagent uses tools
- **THEN** the message is delivered by the next hook of the main conversation
