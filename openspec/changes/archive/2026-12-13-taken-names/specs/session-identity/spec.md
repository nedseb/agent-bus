# session-identity Specification

## ADDED Requirements

### Requirement: A direct message belongs to the session that had the name
A direct message SHALL be for the session that had the name when it was sent, also after another session takes this
name. A message sent to a name that nobody had yet SHALL go to the first session that uses it. With a name fixed in the
configuration, waiting messages SHALL go to the current conversation.

#### Scenario: Message waiting under an old name
- **WHEN** A, known as `old`, has an unread message and becomes `still-a`, and B takes the name `old` later
- **THEN** A receives this message, and B neither receives it nor is woken for it

### Requirement: The new owner of a name inherits nothing
A session that takes the name of a session that is gone SHALL keep its own messages, topics and questions, and MUST NOT
get those of the previous owner, even when this owner had no identifier.

#### Scenario: Owner without identifier
- **WHEN** a session without identifier follows `#shared` as `old`, is gone for a day, and B takes the name `old`
- **THEN** B does not follow `#shared`, and receives none of its waiting announcements

### Requirement: A session does not take its name back from an active one
When a session comes back with the name that it chose, and another session that was active in the last 24 hours has this
name, it SHALL use its automatic name, MUST keep its own messages and topics, and its agent SHALL be told. If the other
session is gone too, it SHALL get its name back.

#### Scenario: Resumed after its name was taken
- **WHEN** A chose `reviewer`, B took this name two days later, and A is resumed
- **THEN** A has its automatic name, receives its own messages, and B keeps the name `reviewer`
