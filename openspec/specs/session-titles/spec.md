# session-titles Specification

## Purpose

How the bus learns the title that a client gave to the conversation of a session, for the names in the web page.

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

### Requirement: Titles stay out of lists and logs
The bus SHALL leave titles out of the list of agents that it gives to agents, and out of its log. This keeps them out of
the way; it does not protect them from a program that has the shared token.

#### Scenario: List of agents
- **WHEN** an agent lists the agents of the bus
- **THEN** it gets no title

#### Scenario: Log of the server
- **WHEN** a hook sends a title
- **THEN** the log of the server does not contain it

### Requirement: A title belongs to one session
The bus MUST NOT show the title of a session for another session that takes over its name, and MUST show the latest title
of a session under every name that it had.

#### Scenario: Name taken over
- **WHEN** a session takes a name that another titled session no longer uses
- **THEN** it does not get the title of that session

### Requirement: The user can keep titles private
The hooks SHALL NOT send titles when the user turned this off in the configuration, and the bus MUST then forget the
title that it knew for the session.

#### Scenario: Titles turned off
- **WHEN** the user sets `share_titles` to `false` and a titled session is active again
- **THEN** the page names this session without its title
