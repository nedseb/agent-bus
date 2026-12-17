# Spec Delta

## ADDED Requirements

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
