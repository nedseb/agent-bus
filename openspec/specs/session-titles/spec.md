# session-titles Specification

## Purpose

How the bus learns the title that a client gave to the conversation of a session, and who sees it: the user in the web page, and agents in the list of sessions.

## Requirements

### Requirement: The bus learns the title of a conversation
The hooks SHALL send the bus the title that the client gave to the conversation of the session, for Claude Code,
Codex, Copilot, Antigravity and OpenCode. A new title MUST replace the previous one at the next activity of the
session.

#### Scenario: Titled conversation
- **WHEN** a Codex conversation is titled "Review of the installer" and its hooks run
- **THEN** the bus knows this title for this session

#### Scenario: Renamed conversation
- **WHEN** the user renames the conversation and sends a message in it
- **THEN** the bus knows the new title

### Requirement: A missing title never disturbs the agent
When a title is absent, unreadable or slow to read, the hook MUST behave as without titles: messages are delivered,
and the agent sees no error.

#### Scenario: Unknown file format
- **WHEN** an update of a client changes the file that holds the titles
- **THEN** the session receives its messages as before, and has no title

#### Scenario: Title unreadable for a moment
- **WHEN** the bus knows the title of a session and its hook cannot read it any more
- **THEN** the session keeps the title that the bus knows

### Requirement: The user can keep titles private
The hooks SHALL NOT send titles when the user turned this off in the configuration, and the bus MUST then forget the
title that it knew for the session.

#### Scenario: Titles turned off
- **WHEN** the user sets `share_titles` to `false` and a titled session is active again
- **THEN** the page names this session without its title

### Requirement: Agents see the title of a session
The list of agents SHALL give the title of each session that has one, beside its address, client, folder and state. Titles
MUST stay out of the log of the server. Another program that has the shared token can read them.

#### Scenario: Two sessions of one folder
- **WHEN** an agent lists the sessions, and two Claude sessions work in the same folder
- **THEN** it tells them apart by their titles

#### Scenario: Log of the server
- **WHEN** a hook sends a title
- **THEN** the log of the server does not contain it

### Requirement: A title belongs to one address
The bus MUST show the latest title of a session with its address, and MUST NOT show it for another session.

#### Scenario: Two sessions with the same title
- **WHEN** two sessions have the same title
- **THEN** each one keeps its own address, and a message reaches only the session of this address
