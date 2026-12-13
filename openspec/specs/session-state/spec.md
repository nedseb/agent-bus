# session-state Specification

## Purpose

What the bus says of a session, in the same words for the user and for agents, and when a silent session can be woken.

## Requirements

### Requirement: A session has one state
The bus SHALL give each session one state: at work, watching, at rest, unknown, or offline after 15 minutes without
contact. The page, `bus_list_agents` and `agent-bus-status` MUST use it. The state MUST be unknown when the session
never reported whether it is at work. `bus_list_agents` MUST also say that a watcher runs, whatever the state.

#### Scenario: Codex whose hooks are not trusted
- **WHEN** a Codex session contacts the bus through its tools only
- **THEN** its state is unknown, with the time of its last contact

#### Scenario: Watcher during a turn
- **WHEN** a session at work has a watcher
- **THEN** `bus_list_agents` says `at work, watching`

#### Scenario: Antigravity ends its turn
- **WHEN** an Antigravity session ends its turn and its watcher runs
- **THEN** it is shown as watching, not at work

### Requirement: The current name says what a session does
After a session changes its name, only the last name that it used SHALL say what it does. A contact under any of its
names SHALL count as a contact of the session.

#### Scenario: Renamed during its turn
- **WHEN** a session at work changes its name, then ends its turn
- **THEN** it is shown at rest at once

### Requirement: A silent session is interrupted after 15 minutes
The page and the wake daemon SHALL consider a session at work as interrupted after 15 minutes without contact, and not
before. It can then be woken like a session at rest, except in VS Code.

#### Scenario: Silent for 14 minutes
- **WHEN** a Claude Code session at work has been silent for 14 minutes
- **THEN** the daemon does not wake it, and the page does not offer it

#### Scenario: Silent for 16 minutes
- **WHEN** the same session has been silent for 16 minutes
- **THEN** the page offers to wake it, and the daemon can wake it
