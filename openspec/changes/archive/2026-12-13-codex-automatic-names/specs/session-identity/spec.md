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

### Requirement: A queued wake-up survives a change of name
When Codex starts a wake-up queued under an earlier name of its session, the messages of this wake-up SHALL be marked as
read, and MUST NOT wake the session again. Those of another session MUST stay unread. An acknowledgement that fails MUST NOT hide other messages.

#### Scenario: Name chosen while a wake-up is queued
- **WHEN** a wake-up is queued for a Codex session, which chooses another name before this turn starts
- **THEN** the message is marked as read when the turn starts

#### Scenario: Prompt of a wake-up copied into another conversation
- **WHEN** the user copies the prompt of a wake-up of A into B, which had the same automatic name
- **THEN** the message still waits for A
