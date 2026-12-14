# web-feed Specification

## ADDED Requirements

### Requirement: Messages to every session stand out
A conversation that starts with a message to every session SHALL have a label that says so in words, in the list and
under its title. The label MUST stay when sessions reply, and MUST NOT rely on color alone.
In the list, an entry that waits for the user only says what it expects from them.

#### Scenario: Announcement with a reply
- **WHEN** a Claude session wrote to every session, and Codex replied
- **THEN** the entry and the open conversation show the label "To everyone"

#### Scenario: Conversation without a topic
- **WHEN** a conversation has neither a topic, nor a label, nor a missing reply
- **THEN** its first message is still clearly apart from the title
