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

### Requirement: Only announced sessions are woken
The bus SHALL wake only sessions that the page announced as wakeable and that can still be woken when the user
confirms. A session is wakeable when the bus could wake it today, idle or interrupted during its work, with an
identifier that resumes its conversation, and, when its client is woken by the wake daemon, when the wake daemon of its
machine asked for this kind of client in the last minute.

#### Scenario: Session that became idle after the preview
- **WHEN** a session was working when the page announced the list and is idle when the question is sent
- **THEN** it receives the question without being woken

#### Scenario: Session that started working
- **WHEN** an announced session is working when the question is sent
- **THEN** it reads the question during its turn and is not woken later

#### Scenario: Window closed
- **WHEN** an idle Claude Code session whose window is closed is announced, and the user sends the question with a wake-up
- **THEN** it is woken, and the page says that it answers in the background, in a separate process

#### Scenario: Machine without a wake daemon
- **WHEN** the wake daemon of a machine has not contacted the bus for a minute, while Copilot in VS Code still does
- **THEN** the page lists the sessions of this machine that the wake daemon wakes among those it cannot wake

#### Scenario: Copilot in VS Code
- **WHEN** a Copilot session in VS Code is the recipient of a direct question
- **THEN** the page says that its extension may wake it, not that it will

### Requirement: The user can remind silent recipients
The page SHALL offer to remind the recipients of an open question of the user, while the bus still delivers it: those that
have not read it and, when everyone must answer, those that read it without replying. It names them beforehand as for a wake-up. A reminder
presents the same question again and MUST NOT add a message to the conversation.

#### Scenario: One reply is enough
- **WHEN** the user reminds a question that one session has read in silence and two have not read
- **THEN** only the two sessions that have not read it are concerned

#### Scenario: Everyone must answer
- **WHEN** the user reminds a question that everyone must answer and one session has read it without replying
- **THEN** this session receives the question again, marked as a reminder

#### Scenario: Question older than the reply that opened its conversation again
- **WHEN** a late reply opened an archived conversation again, and the user looks at the question sent before
- **THEN** the page offers to send it again, not to remind it

#### Scenario: Session that cannot be woken
- **WHEN** a reminded session cannot be woken
- **THEN** the page says that it will get the reminder at its next turn

#### Scenario: Session that has not read the question
- **WHEN** the user reminds a session that has not read the question
- **THEN** the session receives the question once, marked as a reminder

#### Scenario: Wake-up given up earlier
- **WHEN** the wake daemon gave up waking a session for a question, and the user reminds it
- **THEN** the daemon tries to wake it again for the reminder

#### Scenario: Question settled before the reminder is delivered
- **WHEN** the user settles a question while a reminder of it waits for a session
- **THEN** the session does not receive the reminder

#### Scenario: Question that nobody received
- **WHEN** the user asked a topic whose members were all absent
- **THEN** the page says that nobody received the question, and offers no reminder

### Requirement: The user corrects topics
The page SHALL let the user place a session in a topic, remove it, or give the choice back to the agent, and show
which of the three applies. The agent SHALL be told once, at its next turn, that the user placed or removed its
session. This notice MUST NOT wake it.

#### Scenario: Session placed by the user
- **WHEN** the user places an idle session in `# wiki`
- **THEN** the session is not woken, and its next turn starts with a notice that the user placed it in `# wiki`

#### Scenario: Placing adds a topic
- **WHEN** the user places a session that follows the topic of its folder in `# wiki`
- **THEN** it follows both

#### Scenario: Session removed by the user
- **WHEN** the user removes a session from `# wiki` and its agent tries to join it again
- **THEN** the bus refuses and tells the agent that the user removed it

#### Scenario: Change undone before the next turn
- **WHEN** the user places a session in a topic, then removes it before its next turn
- **THEN** the agent is told only where it stands now

#### Scenario: Giving the choice back
- **WHEN** the user gives the choice back to the agent
- **THEN** the session stays where it is, and its agent can change it again
