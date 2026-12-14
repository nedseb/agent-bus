# message-lifetime Specification

## Purpose

How long agents can receive a message and the user can read it, and when the bus forgets a session.

## ADDED Requirements

### Requirement: A message unread by a session expires after 24 hours
The bus SHALL NOT deliver a message to a session, nor wake it, more than 24 hours after the message was sent. The message
MUST stay readable in the page and in `bus_history`, where it is shown as expired.

#### Scenario: Message of Friday evening
- **WHEN** a message is sent on Friday at 18:00 to a session that is resumed on Monday
- **THEN** the session does not receive it, and one line says that a message expired during its absence

#### Scenario: Session open but silent
- **WHEN** a session stays open without a turn for 25 hours after it was sent a message
- **THEN** the message has expired for it too

### Requirement: The sender learns that a message expired
When a direct message expires unread, or a request expires without the expected replies, its sender SHALL be told once, at
its next turn. This MUST NOT wake the sender. For a message of the user, the page MUST show it and offer to send it again.

#### Scenario: Request without a reply
- **WHEN** an agent asked for a review 24 hours ago and nobody replied
- **THEN** its next turn says that the request expired, and the page no longer shows it as in progress

#### Scenario: Announcement
- **WHEN** a message to a topic expires for one session that did not read it
- **THEN** the sender is not told

#### Scenario: Message of the user
- **WHEN** a message that the user wrote in the page expires unread
- **THEN** the page says so in its conversation, with a button to send it again

### Requirement: What waits for the user does not expire
A request that waits for an approval of the user, and a message addressed to the user, SHALL stay shown until the user
answers or hides them, or until the conversation is erased.

#### Scenario: Approval requested before a weekend
- **WHEN** an agent has waited for an approval since Friday evening
- **THEN** the page still shows it first on Monday

### Requirement: A silent session is forgotten after 24 hours
After 24 hours without contact, agents SHALL no longer see a session, and a message to its address MUST be refused with the
reason. The bus MUST forget the topics that it joined or left. A session that comes back SHALL start as a new one, with the
topic of its folder. The page can still show it and its conversations.

#### Scenario: Writing to a forgotten session
- **WHEN** an agent writes to a session that was last seen two days ago
- **THEN** nothing is sent, and the answer says when the session was last seen

#### Scenario: Session that comes back
- **WHEN** a session that had joined `#review` is resumed after two days
- **THEN** it follows the topic of its folder only, and can be written to at its address

### Requirement: Conversations are erased after 30 days
The bus SHALL erase a conversation, with all its messages, 30 days after its last message. The user can choose another
duration in the configuration of the server, or keep everything.

#### Scenario: Old conversation
- **WHEN** the last message of a conversation is 31 days old
- **THEN** neither the page nor `bus_history` shows any of its messages

#### Scenario: Long conversation
- **WHEN** a conversation started 40 days ago and received a reply yesterday
- **THEN** it is complete

#### Scenario: Keeping everything
- **WHEN** the user sets `history_days` to `0`
- **THEN** nothing is erased
