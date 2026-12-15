# Spec Delta

## ADDED Requirements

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

## MODIFIED Requirements

### Requirement: An absent session keeps its topics
A session is absent 24 hours after its last contact, unless it is open. `bus_list_agents` SHALL leave it out, and messages to a group are not
for it. When it comes back, it MUST have the same address, as `session-identity` says, and the same topics. The bus forgets it 30 days after its last
contact, but not while it is open, nor while one of its conversations remains.

#### Scenario: Back after a weekend
- **WHEN** a session that had joined `#review` is resumed after three days
- **THEN** it still follows `#review`, and one line says how many messages of this topic, and to every session, it missed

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
