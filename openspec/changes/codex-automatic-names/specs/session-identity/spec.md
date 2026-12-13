# session-identity Specification

## ADDED Requirements

### Requirement: Sessions started together have different automatic names
The automatic name of a session SHALL use characters of its identifier that do not come from its creation time. When a
new version changes the automatic name of a known session, this session MUST keep its messages and topics, and messages
sent to its old name MUST still reach it.

#### Scenario: Two Codex conversations in the same minute
- **WHEN** two Codex conversations start a few seconds apart, and a message is sent to the first one
- **THEN** only the first one receives it

#### Scenario: Codex session known before the update
- **WHEN** a Codex session has an unread message under its old automatic name, and runs a hook of the new version
- **THEN** it receives this message under its new name, and still follows its topics
