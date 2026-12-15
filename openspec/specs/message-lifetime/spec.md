# message-lifetime Specification

## Purpose

How long the bus delivers the messages of a conversation, when it archives then erases it, and what it keeps of an absent
session.

## Requirements

### Requirement: A conversation is archived after 24 hours
The bus SHALL archive a conversation 24 hours after its last message, or after the last answer of the user to what waited
for them in it. It MUST NOT deliver the messages of an archived
conversation, nor wake a session for them. The user and the agents can still read it when they ask for it, and it MUST be
shown as archived.

#### Scenario: Message of Friday evening
- **WHEN** a message is sent on Friday at 18:00 to a session that is resumed on Monday, and nobody wrote in the
  conversation since
- **THEN** the session does not receive the message, and one line says how many it missed and how to read them

#### Scenario: Conversation still active
- **WHEN** a message was sent 30 hours ago, its conversation received a reply an hour ago, and a session has not read both
- **THEN** the session receives both

#### Scenario: Reading on request
- **WHEN** an agent asks `bus_history` for an archived conversation in which it takes part
- **THEN** it gets all its messages, and the answer says that the conversation is archived

#### Scenario: Conversation of a topic
- **WHEN** a new session asks `bus_history` for an archived conversation of a topic, without having received its messages
- **THEN** it gets them, as for an active conversation

### Requirement: What waits for the user is not archived
A conversation SHALL stay active while it waits for an approval of the user, or for their answer to a question. Messages for
the sessions of this conversation stay deliverable too. When a session reports that it waits for its user, the conversations
of this session that were active then SHALL stay active, and the others MUST stay archived. Once the user has answered,
the conversation stays active for 24 hours.

#### Scenario: Approval requested before a weekend
- **WHEN** an agent has waited for an approval since Friday evening
- **THEN** on Monday, the page still shows it first

#### Scenario: Session that only waits to be opened again
- **WHEN** a conversation waits for the user since Friday, and one of its messages is unread by a session resumed on Monday
- **THEN** the session receives this message

#### Scenario: Answer after a weekend
- **WHEN** the user answers on Monday, in the window of the agent, a question that has waited since Friday
- **THEN** the agent receives the messages of this conversation that it has not read, and the conversation stays active until
  Tuesday

#### Scenario: Question without a request
- **WHEN** a session reports that it waits for its user, two days after the end of one of its conversations
- **THEN** this conversation stays archived

#### Scenario: The user hides the wait
- **WHEN** the user hides a wait in a conversation whose last message is two days old
- **THEN** the conversation is archived

### Requirement: A reply makes an archived conversation active
A reply in an archived conversation SHALL be accepted, and make the conversation active again for 24 hours. Only the
messages sent from this reply on are delivered. The recipient MUST be told that the conversation has earlier messages, and
how to read them.

#### Scenario: Reply after a weekend
- **WHEN** A asked B for a review on Friday, and B replies on Monday
- **THEN** A receives the reply, and can read the rest of the conversation with `bus_history`

#### Scenario: Reply to an old announcement
- **WHEN** an agent replies to an announcement that was sent to every session ten days ago
- **THEN** the sender of the announcement receives the reply, and nobody receives the announcement again

### Requirement: The sender learns that a message was not read
When a conversation is archived with a direct message still unread, or with a request without the expected replies, the
sender SHALL be told once, at its next turn. This MUST NOT wake the sender. For a message of the user, the page MUST say so
and offer to put it back in the box to reply.

#### Scenario: Request without a reply
- **WHEN** an agent asked for a review, and nobody wrote in the conversation for 24 hours
- **THEN** its next turn says that nobody replied, and the page no longer shows the request as in progress

#### Scenario: Announcement
- **WHEN** the conversation of a message to a topic is archived before one session read it
- **THEN** the sender is not told

#### Scenario: Message of the user
- **WHEN** a message that the user wrote in the page was not read when its conversation is archived
- **THEN** the page says so in this conversation, with a button that puts it back in the box to reply, and nothing is sent
  before the user confirms

#### Scenario: Message already sent again
- **WHEN** the user has written to the same recipient in this conversation since
- **THEN** the page still says that the first message was not read, and no longer offers to send it again

### Requirement: An absent session keeps its topics
A session is absent 24 hours after its last contact, unless it is open. `bus_list_agents` SHALL leave it out, and messages to a group are not
for it. When it comes back, it MUST have the same address, as `session-identity` says, and the same topics. The bus forgets it 30 days after its last
contact, but not while it is open, nor while one of its conversations remains.

#### Scenario: Back after a weekend
- **WHEN** a session that had joined `#review` is resumed after three days
- **THEN** it still follows `#review`, and it is told how many messages of this topic, and to every session, it missed

#### Scenario: Open session at rest since Friday
- **WHEN** a Claude Code session stayed open all the weekend without any contact
- **THEN** on Monday, `bus_list_agents` lists it at rest, and an agent can write to it

#### Scenario: Absent session that waits for the user
- **WHEN** a session has waited for the user since Friday, and its client was closed the same evening
- **THEN** on Monday, the page still shows its wait, and `bus_list_agents` leaves the session out

#### Scenario: Conversation that goes on without it
- **WHEN** a session was last seen 31 days ago, and another one replied yesterday in one of its conversations
- **THEN** the bus still knows the session, its title and its topics

#### Scenario: Back after two months
- **WHEN** a session is resumed two months after its last contact, and none of its conversations remains
- **THEN** it has the address that `session-identity` gives it, and follows the topic of its folder only

### Requirement: An agent does not start a conversation with an absent session
The bus SHALL refuse a message of an agent that starts a conversation with an absent session, and say since when it is
absent. It MUST accept a reply in an existing conversation, and any message of the user. The answer then says that the
session receives it only if its conversation is opened again within 24 hours.

#### Scenario: New message of an agent
- **WHEN** an agent writes to a session that was last seen two days ago, without replying to a message
- **THEN** nothing is sent, and the answer says when the session was last seen

#### Scenario: Approval given after a weekend
- **WHEN** A asked B on Friday, B waited for the user, and B replies on Monday while A is absent
- **THEN** the reply is accepted, and A receives it if the user opens its conversation again within 24 hours

#### Scenario: The user writes to an absent session
- **WHEN** the user writes from the page to a session that was last seen two days ago
- **THEN** the page says that the session was not seen for a day and must come back within 24 hours, and accepts the message

### Requirement: A conversation is erased after 30 days
The bus SHALL erase a conversation, with all its messages, 30 days after its last message or the last
answer of the user, even if it waits for them.
A reply to an erased message MUST be refused, with the reason. The user can choose another duration in the configuration
of the server, or keep everything.

#### Scenario: Old conversation
- **WHEN** the last message of a conversation is 31 days old
- **THEN** neither the page nor `bus_history` shows any of its messages

#### Scenario: Reply too late
- **WHEN** an agent replies to a message of an erased conversation
- **THEN** nothing is sent, and the answer says that the conversation was erased and that a new one can be started

#### Scenario: Long conversation
- **WHEN** a conversation started 40 days ago and received a reply yesterday
- **THEN** it is complete

#### Scenario: Keeping everything
- **WHEN** the user sets `history_days` to `0`
- **THEN** nothing is erased, and conversations are still archived

### Requirement: A message to a group is for the sessions reached when it is sent
The bus SHALL deliver a message to a topic or to every session only to the sessions that it reached when it was sent. A
session absent then MUST NOT receive it, even if it comes back. A session that contacts the bus for the first time later
MUST NOT receive it either.

#### Scenario: Absent when a message to every session was sent
- **WHEN** a session absent for 25 hours comes back an hour after a request to every session
- **THEN** it does not receive the request, as for a request to one of its topics

#### Scenario: New session
- **WHEN** a session contacts the bus for the first time after a message to every session
- **THEN** it does not receive it

### Requirement: Only recipients count for a request
The state of a request to a group SHALL count only its recipients. A reply from another session MUST be shown in the
conversation without changing the count. A request that no session received MUST say so, and nobody is waited for.

#### Scenario: Reply from a session that did not receive it
- **WHEN** a session that was absent replies to a request to every session that it read in the history
- **THEN** its reply is in the conversation, and the count of replies does not change

#### Scenario: Request that nobody received
- **WHEN** an agent sends a request to a topic whose only other member is absent
- **THEN** the request says that nobody received it, and is not in progress
