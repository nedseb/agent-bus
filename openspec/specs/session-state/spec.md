# session-state Specification

## Purpose

What the bus says of a session, in the same words for the user and for agents, and when a silent session can be woken.

## Requirements

### Requirement: A session has one state
The bus SHALL give each session one state: at work, watching, at rest, unknown, client open, or offline. The page,
`bus_list_agents` and `agent-bus-status` MUST use it, with the time of the last contact. The state MUST be unknown when the
session never reported whether it is at work. `bus_list_agents` MUST also say that a watcher runs, whatever the state.

#### Scenario: Codex whose hooks are not trusted
- **WHEN** a Codex session contacted the bus a minute ago through its tools only
- **THEN** its state is unknown, with the time of its last contact

#### Scenario: Codex at rest
- **WHEN** a Codex session has been at rest for 20 minutes, and its client is open
- **THEN** its state is client open, with the time of its last contact

#### Scenario: Watcher during a turn
- **WHEN** a session at work has a watcher
- **THEN** `bus_list_agents` says `at work, watching`

#### Scenario: Antigravity ends its turn
- **WHEN** an Antigravity session ends its turn and its watcher runs
- **THEN** the page shows it as listening, `bus_list_agents` says `at rest, watching`, and neither says that it is at work

#### Scenario: Client that sends no sign of life
- **WHEN** a session whose tool server has the previous version made its last contact 16 minutes ago
- **THEN** it is shown offline

### Requirement: A silent session is interrupted after 15 minutes
The page and the wake daemon SHALL consider a session at work as interrupted after 15 minutes without contact, and not
before. It can then be woken like a session at rest, except in VS Code.

#### Scenario: Silent for 14 minutes
- **WHEN** a Claude Code session at work has been silent for 14 minutes
- **THEN** the daemon does not wake it, and the page does not offer it

#### Scenario: Silent for 16 minutes
- **WHEN** the same session has been silent for 16 minutes
- **THEN** the page offers to wake it, and the daemon can wake it

### Requirement: The bus knows which clients are open
The tool server of a client SHALL send the bus a sign of life every 30 seconds while it runs. The bus MUST consider the client
closed after 90 seconds without one. When a client has one conversation at a time, the bus SHALL say that the last one that
contacted it is open. When a client has several, the bus MUST only say that the client is open, unless a watcher listens
for the session.

#### Scenario: Claude Code at rest
- **WHEN** a Claude Code session without a watcher has been at rest for 3 hours in an open terminal
- **THEN** it is shown at rest, with the time of its last contact, and not offline

#### Scenario: Window closed
- **WHEN** the user closes the terminal of a Claude Code session
- **THEN** it is shown offline at most 2 minutes later

#### Scenario: New conversation in the same window
- **WHEN** the user of Claude Code runs `/clear`, then writes nothing, in a window that already gave a sign of life
- **THEN** the old conversation is offline at once, and the new one is not listed before its first contact

#### Scenario: Conversation resumed where nothing gives a sign of life
- **WHEN** a conversation closed for an hour is resumed in a client that sends no sign of life, and makes a contact
- **THEN** it is not shown offline, and the rule of 15 minutes applies

#### Scenario: Wake-up beside an open window
- **WHEN** a Claude Code session is at rest in an open window, and a wake-up of this session in the background ends
- **THEN** it is still at rest, and not offline

#### Scenario: Two Codex conversations
- **WHEN** two Codex conversations share one program, and both have been silent for an hour
- **THEN** both say that their client is open, and neither says that the conversation is

#### Scenario: Computer that slept
- **WHEN** the computer wakes up after a night, with a Claude Code session at rest in an open window
- **THEN** within a minute, the session is at rest and no longer offline

#### Scenario: Bus restarted
- **WHEN** the server restarts in less than a minute
- **THEN** no open session is shown offline

### Requirement: What a session reported becomes old
A session that is not known to be open SHALL keep the state that it reported for 15 minutes after its last contact, unless
its client closed since. It is then client open, or offline. An open session keeps its state, but one at work MUST become
unknown after 15 minutes without contact.

#### Scenario: Open session, long silent at work
- **WHEN** a Claude Code session reported that it is at work, then made no contact for 20 minutes in an open terminal
- **THEN** its state is unknown, with the time of its last contact, and not offline

#### Scenario: Client closed five minutes after a contact
- **WHEN** a Claude Code session made a contact, and its client closed 5 minutes ago
- **THEN** it is offline, without waiting for the 15 minutes

### Requirement: A sign of life is not a contact
A sign of life MUST NOT change the last contact of a session, nor whether it is at work. It MUST NOT deliver a message, mark
one as read, nor delay a tool call.

#### Scenario: Session interrupted during its work
- **WHEN** a Claude Code session at work has made no contact for 16 minutes, and its client is open
- **THEN** the daemon can wake it, as before

#### Scenario: Server stopped
- **WHEN** the bus does not answer
- **THEN** the client and its tools go on, and signs of life resume when the bus is back
