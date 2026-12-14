# session-titles Specification

## ADDED Requirements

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

## REMOVED Requirements

### Requirement: Titles stay out of lists and logs
**Reason**: Without chosen names, agents need titles to recognise a session.
**Migration**: Set `share_titles` to `false` to keep them private.

### Requirement: A title belongs to one session
**Reason**: Replaced by "A title belongs to one address": an address is computed from the conversation.
**Migration**: None.
