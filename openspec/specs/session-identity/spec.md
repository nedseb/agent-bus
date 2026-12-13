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

### Requirement: A direct message belongs to the session that had the name
A direct message SHALL be for the session that had the name when it was sent, also after another session takes this
name. A message sent to a name that nobody had yet SHALL go to the first session that uses it. With a name fixed in the
configuration, waiting messages SHALL go to the current conversation.

#### Scenario: Message waiting under an old name
- **WHEN** A, known as `old`, has an unread message and becomes `still-a`, and B takes the name `old` later
- **THEN** A receives this message, and B neither receives it nor is woken for it

### Requirement: The new owner of a name inherits nothing
A session that takes the name of a session that is gone SHALL keep its own messages, topics and questions, and MUST NOT
get those of the previous owner, even when this owner had no identifier.

#### Scenario: Owner without identifier
- **WHEN** a session without identifier follows `#shared` as `old`, is gone for a day, and B takes the name `old`
- **THEN** B does not follow `#shared`, and receives none of its waiting announcements

### Requirement: A session does not take its name back from an active one
When a session comes back with the name that it chose, and another session that was active in the last 24 hours has this
name, it SHALL use its automatic name, MUST keep its own messages and topics, and its agent SHALL be told. If the other
session is gone too, it SHALL get its name back.

#### Scenario: Resumed after its name was taken
- **WHEN** A chose `reviewer`, B took this name two days later, and A is resumed
- **THEN** A has its automatic name, receives its own messages, and B keeps the name `reviewer`
