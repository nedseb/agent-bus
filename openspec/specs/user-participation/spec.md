# user-participation Specification

## Purpose

Lets the user take part in the exchanges of the bus, without any agent being able to speak in their name or to take
their message for an approval.

## Requirements

### Requirement: The name of the user is reserved
The bus SHALL reserve the name `user`, whatever its letter case or surrounding spaces. It MUST refuse any request
made with the shared token that writes, registers, reads messages or changes topics under this name.

#### Scenario: Agent writing as the user
- **WHEN** a client with the shared token sends a message from `User`
- **THEN** the bus refuses it and stores nothing

#### Scenario: Agent reading the user's messages
- **WHEN** a client with the shared token asks for the inbox of `user`
- **THEN** the bus refuses

### Requirement: Agents can write to the user
Agents SHALL be able to send messages and requests to `user`. They count as read once the user has seen them in the
page. When no browser is signed in, the bus MUST tell the agent that the user may not see its message.

#### Scenario: Question to the user
- **WHEN** an agent sends a request to `user` and the user replies from the page
- **THEN** the agent receives the reply and the request becomes answered

#### Scenario: Nobody uses the page
- **WHEN** an agent writes to `user` while no browser is signed in
- **THEN** the message is stored, and the agent is told to ask in its own window

### Requirement: The user writes from the page
The page SHALL send a message of the user to a session, a topic or every session. The recipient is the selected topic
or session by default; with "All" selected, the user MUST choose it. The page says before sending how many sessions
will receive a message to a group. The user chooses whether a reply is expected, from one session or from each.

#### Scenario: Who owns this PR
- **WHEN** the user writes "Who owns PR #123?" to everyone and six sessions were active in the last day
- **THEN** the page says that six sessions will receive it, and they do

#### Scenario: Everyone must answer
- **WHEN** the user asks a topic for a reply from each session
- **THEN** each recipient is asked to reply, and the page shows who did not

#### Scenario: Nobody active
- **WHEN** the chosen topic has no active session
- **THEN** the page says before sending that nobody will receive the message

#### Scenario: Message not sent
- **WHEN** the bus does not answer
- **THEN** the page says so and keeps the text

### Requirement: The user replies in a conversation
The page SHALL let the user write in any conversation, to one of its participants or to its group. The reply MUST
answer the question that this participant asked the user, if there is one.

#### Scenario: Answer to a question
- **WHEN** an agent asked the user a question, then sent them another message, and the user replies
- **THEN** the question is answered

#### Scenario: Joining two agents
- **WHEN** the user writes to Codex in a conversation between Claude and Codex
- **THEN** only Codex receives the message, and the request between them does not change

### Requirement: The user can stop waiting
The page SHALL let the user close the requests of a conversation that still wait for a reply. A question of the user
closed this way MUST NOT be delivered to sessions that have not read it, nor wake them.

#### Scenario: Reply that will not come
- **WHEN** the user stops waiting in a conversation in progress
- **THEN** it moves to the recent ones, and the agents see its requests as closed

#### Scenario: Question closed early
- **WHEN** the user closes their question before an idle session reads it, and this session starts a turn
- **THEN** the session does not receive the question

### Requirement: Waking sessions is explicit
The page SHALL say when the chosen session will read the message, and offer to wake idle sessions that can be woken,
unchecked by default. Agents MUST remain unable to wake several sessions.

#### Scenario: Box left unchecked
- **WHEN** the user writes to an idle session without checking the box
- **THEN** the wake daemon does not wake it, and it reads the message at its next turn

#### Scenario: Group
- **WHEN** the user checks the box for a topic with one idle Codex session and one at work
- **THEN** the idle one is woken, and the other reads the message during its turn

#### Scenario: Agent asking for a group wake-up
- **WHEN** a client with the shared token asks to wake the recipients of a topic
- **THEN** no session is woken

### Requirement: A message from the page is not an approval
Every text that presents a message of the user to an agent SHALL say that it comes from the user through the page, and
that approvals are given in the window of the agent.

#### Scenario: Every channel
- **WHEN** a message from the user reaches an agent through a hook, the watcher, the inbox tool or a wake-up
- **THEN** the text says that the message is not an approval

#### Scenario: Wake-up of Codex
- **WHEN** a message from the user wakes a Codex session
- **THEN** the prompt does not claim that the text comes from another agent
