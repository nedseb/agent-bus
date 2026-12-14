# web-feed Specification

## ADDED Requirements

### Requirement: A message leads to the box of its sender
Each message SHALL show the title of the session that sent it, when it has one. Selecting the name of a session in a message
MUST open the tab of this session.

#### Scenario: From a message to its sender
- **WHEN** the user selects the name of a Claude session in a message
- **THEN** the tab of this session opens, with its title, address, folder and state

## MODIFIED Requirements

### Requirement: A session can be followed alone
Selecting a session SHALL open a tab with the conversations in which it takes part. The user can keep all of them, only
those where it wrote, or only those where it received a message. Only one such tab is open at a time, and the user can
close it.

#### Scenario: Idle Codex session
- **WHEN** the user selects an idle Codex session
- **THEN** a tab with its name shows its conversations, its client, its folder and since when it is idle

#### Scenario: What a session received
- **WHEN** the user keeps only what the session received
- **THEN** the tab shows the conversations with a message for this session, including those of its topics and to everyone

## REMOVED Requirements

### Requirement: A session appears once
**Reason**: The bus refuses callers that it cannot identify, so there is no unidentified name to group.
**Migration**: None.
