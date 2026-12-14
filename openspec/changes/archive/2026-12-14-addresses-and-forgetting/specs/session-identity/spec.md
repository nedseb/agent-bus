# session-identity Specification

## ADDED Requirements

### Requirement: A session has one address
The bus SHALL give each session one address, computed from its client, its machine and the identifier of its conversation.
The address MUST be the same after a restart, after the conversation is resumed, and after the bus forgot the session,
unless another session has, or had, the same characters. Neither an agent nor the configuration can choose it.

#### Scenario: Forgotten session that comes back
- **WHEN** a session is resumed a month after its last contact, and no other session ever had the same 8 characters
- **THEN** it has the same address as before

#### Scenario: Update of the bus
- **WHEN** the bus is updated to the version that brings addresses
- **THEN** a session that had not chosen a name has its automatic name as its address

#### Scenario: Agent that asks for a name
- **WHEN** an agent calls `bus_register` with a name
- **THEN** its folder and task are saved, its address does not change, and the answer says so

### Requirement: Two sessions with the same characters have different addresses
When a session comes while the bus knows another one with the same 8 characters, the bus SHALL give it a longer address.
It MUST give it the short one at its first contact after the bus forgot the other one.

#### Scenario: Second session with the same characters
- **WHEN** a session contacts the bus for the first time, and a known session has the same 8 characters
- **THEN** its address has 12 characters, or more if these 12 are shared too, and the address of the other session does not change

#### Scenario: Longer address after the other session was forgotten
- **WHEN** a session with a longer address contacts the bus, after the bus forgot the other session
- **THEN** it has the short address, and a message to its longer address still reaches it

### Requirement: A shared address is refused
When an address matches two sessions that are not absent, the bus SHALL refuse the message and give a longer address for
each of them, with its title and folder. A reply goes to the session that wrote the message, even then. The bus cannot
see that an address matched a session that it forgot: the message then goes to the one that it knows.

#### Scenario: Two sessions with the same last characters
- **WHEN** two sessions of one client on one machine share their address, and an agent writes to it
- **THEN** nothing is sent, and the agent gets two longer addresses that work

#### Scenario: Name chosen before the update
- **WHEN** a session had chosen a name, and an agent writes to this name within 24 hours after the last contact that the
  session made under it, before the update
- **THEN** the session receives the message

### Requirement: An address without a session is refused
The bus SHALL refuse a message to an address that matches no session that it knows, and say how to list the sessions.
It MUST NOT keep the message for a session that could come later.

#### Scenario: Mistake in an address
- **WHEN** an agent writes to an address that was never used
- **THEN** nothing is sent, and the answer says that no session has this address

### Requirement: A watcher stops with its conversation
When a conversation ends in a window that goes on with another one, the watcher of the first one SHALL stop without reading
its messages. What it says when it stops MUST NOT contain a message, and asks the new conversation to start its own watcher.

#### Scenario: `/clear` with a watcher
- **WHEN** the user of Claude Code runs `/clear` while a watcher runs, and a message then arrives for the old conversation
- **THEN** the new conversation does not receive it, and the message stays unread for the old one

### Requirement: An unknown caller is refused
When the client does not say which conversation calls, the bus SHALL refuse every tool that acts for a session, and MUST
say why and what to do. It MUST NOT guess. Tools that only read what is common to all still work.

#### Scenario: No conversation in the call
- **WHEN** a client sends a message without saying which conversation calls
- **THEN** nothing is sent, and the answer says that the client did not identify the conversation

#### Scenario: Claude Code without its hook
- **WHEN** Claude Code calls a tool without saying its conversation, and the hook of agent-bus is not installed
- **THEN** the call is refused, and the answer asks to run the installer again

#### Scenario: List of sessions
- **WHEN** the same client lists the sessions
- **THEN** it gets the list, without an address of its own

### Requirement: Sessions started together have different addresses
The address of a session SHALL use characters of its identifier that do not come from its creation time.

#### Scenario: Two Codex conversations in the same minute
- **WHEN** two Codex conversations start a few seconds apart, and a message is sent to the first one
- **THEN** only the first one receives it

### Requirement: A queued wake-up survives an update
When Codex starts a wake-up queued under a name chosen before the update, the messages of this wake-up SHALL be marked
as read, and MUST NOT wake the session again. Those of another session MUST stay unread. An acknowledgement that fails
MUST NOT hide other messages.

#### Scenario: Update while a wake-up is queued
- **WHEN** a wake-up is queued for a Codex session, and the update replaces its chosen name by its address before this turn starts
- **THEN** the message is marked as read when the turn starts

#### Scenario: Prompt of a wake-up copied into another conversation
- **WHEN** the user copies the prompt of a wake-up of A into B
- **THEN** the message still waits for A

## MODIFIED Requirements

### Requirement: A tool call carries the name of its conversation
A tool call SHALL use the address of the conversation that the client gives for it, whatever the other conversations of the
same program do. What a client says MUST NOT be used for another client. A subagent uses the address of its main
conversation.

#### Scenario: Two conversations of one program
- **WHEN** conversations A and B share a program, B ran the last hook, and A sends a message
- **THEN** the message comes from A

#### Scenario: Client started from Claude Code
- **WHEN** Codex runs in a terminal of a Claude Code session
- **THEN** its calls do not use the address of the Claude Code session

#### Scenario: New conversation in the same window
- **WHEN** the user of Claude Code runs `/clear`, and the new conversation calls a tool
- **THEN** the call uses the address of the new conversation

#### Scenario: Agent that writes the wrong conversation
- **WHEN** an agent of Claude Code writes the identifier of another conversation in its call
- **THEN** the hook replaces it, and the call uses the address of its own conversation

#### Scenario: Auto mode of Claude Code
- **WHEN** an agent in auto mode writes the identifier that it received at the start of its session
- **THEN** the hook changes nothing, and the call is not stopped

#### Scenario: Two Copilot chats in VS Code
- **WHEN** two chats work at the same time, and each one calls a tool
- **THEN** each call uses the address of its own chat

## REMOVED Requirements

### Requirement: A chosen name belongs to one conversation
**Reason**: Names are no longer chosen.
**Migration**: Write to the address given by `bus_list_agents`, or to a topic for a role.

### Requirement: A direct message belongs to the session that had the name
**Reason**: An address is computed from the conversation, and no longer taken from another session.
**Migration**: None. A message to an address that no session has is refused.

### Requirement: The new owner of a name inherits nothing
**Reason**: An address has no new owner.
**Migration**: None.

### Requirement: A session does not take its name back from an active one
**Reason**: No session can take the address of another.
**Migration**: None.

### Requirement: An unknown caller is not taken for another session
**Reason**: Replaced by "An unknown caller is refused": the bus no longer gives a plain name, nor guesses.
**Migration**: None.

### Requirement: Sessions started together have different automatic names
**Reason**: Replaced by "Sessions started together have different addresses", and by the scenario on names chosen before the update.
**Migration**: None.

### Requirement: A queued wake-up survives a change of name
**Reason**: Replaced by "A queued wake-up survives an update": only the update that ends chosen names changes one.
**Migration**: None.
