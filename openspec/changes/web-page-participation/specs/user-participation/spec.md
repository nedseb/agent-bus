# Spec Delta

## REMOVED Requirements

### Requirement: Messages to the user are refused until they can answer
**Reason**: the user can now read these messages and answer them from the page.
**Migration**: none. Agents that kept asking in their own window can go on.

## ADDED Requirements

### Requirement: Agents can write to the user
Agents SHALL be able to send messages and requests to `user`. They count as read once the page has displayed them in a
visible tab.

#### Scenario: Question to the user
- **WHEN** an agent sends a request to `user` and the user replies from the page
- **THEN** the agent receives the reply and the request becomes answered

### Requirement: The user can ask a question
The page SHALL send a question to the selected topic by default, to every session by default when "All messages" is
selected, or to the session chosen by the user. The button MUST say how many sessions will receive it. A question
always expects a reply.

#### Scenario: Who owns this PR
- **WHEN** "All messages" is selected, six sessions are active and the user writes "Who owns PR #123?"
- **THEN** the button reads "Ask 6 sessions", and these six sessions receive the question

#### Scenario: Everyone must answer
- **WHEN** the user checks "everyone must answer" for a topic
- **THEN** each recipient is asked to reply, and the page shows who did not

#### Scenario: Nobody active
- **WHEN** the chosen topic has no active session
- **THEN** the page says before sending that nobody will receive the question

### Requirement: The user can reply, settle and close
The page SHALL let the user reply to a message, which answers its sender without expecting a reply, settle their own
questions, and close any other request that is still waiting. A question settled by the user MUST NOT be delivered to
recipients that have not read it, nor wake them.

#### Scenario: Question settled early
- **WHEN** the user settles a question that an idle session has not read, and this session starts a turn
- **THEN** the session does not receive the question

#### Scenario: Reply after settling
- **WHEN** a session that had read the question replies after it was settled
- **THEN** the reply is shown under the question, which stays settled

#### Scenario: Closing a request between agents
- **WHEN** the user closes a waiting request
- **THEN** it shows "Closed" and leaves the "Waiting" filter

### Requirement: Waking sessions is explicit
The page SHALL offer to wake the idle recipients of a question, unchecked by default, and name beforehand the sessions
it will wake and those it cannot, with the reason. Agents MUST remain unable to wake several sessions.

#### Scenario: Preview
- **WHEN** a topic has an idle Claude Code session, an idle Codex session and an idle Antigravity session without watcher
- **THEN** the page announces that it wakes the first two and cannot wake the third

#### Scenario: Box left unchecked
- **WHEN** the user sends a question without checking the box
- **THEN** no session is woken by the wake daemon, and the page says that sessions with a watcher wake anyway

#### Scenario: Agent asking for a group wake-up
- **WHEN** a client with the shared token asks to wake the recipients of a topic
- **THEN** no session is woken

### Requirement: Only announced sessions are woken
The bus SHALL wake only sessions that the page announced and that can still be woken when the user confirms. A session
is wakeable when the wake daemon supports its client, it is idle, has no active watcher, was seen in the last 24 hours,
and its machine's wake daemon contacted the bus in the last minute.

#### Scenario: Session that became idle after the preview
- **WHEN** a session was working when the page announced the list and is idle when the question is sent
- **THEN** it receives the question without being woken

#### Scenario: Session that started working
- **WHEN** an announced session is working when the question is sent
- **THEN** it reads the question during its turn and is not woken later

#### Scenario: Machine without a wake daemon
- **WHEN** the wake daemon of a machine has not contacted the bus for a minute
- **THEN** the page lists the sessions of this machine among those it cannot wake

### Requirement: The user can remind silent recipients
The page SHALL offer to remind the recipients of an open question of the user: those that have not read it and, when
everyone must answer, those that read it without replying. It names them beforehand as for a wake-up. A reminder
presents the same question again and MUST NOT add a message to the feed.

#### Scenario: One reply is enough
- **WHEN** the user reminds a question that one session has read in silence and two have not read
- **THEN** only the two sessions that have not read it are concerned

#### Scenario: Everyone must answer
- **WHEN** the user reminds a question that everyone must answer and one session has read it without replying
- **THEN** this session receives the question again, marked as a reminder

#### Scenario: Session that cannot be woken
- **WHEN** a reminded session cannot be woken
- **THEN** the page says that it will get the reminder at its next turn

### Requirement: A message from the page is not an approval
Every text that presents the user's message to an agent SHALL say that it comes from the user through the page, and
that approvals are given in the agent's own window.

#### Scenario: Every channel
- **WHEN** a message from the user reaches an agent through a hook, the watcher, the inbox tool or a wake-up
- **THEN** the text says that the message is not an approval

#### Scenario: Wake-up of Codex
- **WHEN** a question from the user wakes a Codex session
- **THEN** the prompt does not claim that the text comes from another agent

### Requirement: The user corrects topics
The page SHALL let the user place a session in a topic, remove it, or give the choice back to the agent, and show
which of the three applies. The agent SHALL be told once, at its next turn, that the user placed or removed its
session. This notice MUST NOT wake it.

#### Scenario: Session placed by the user
- **WHEN** the user places an idle session in `# wiki`
- **THEN** the session is not woken, and its next turn starts with a notice that the user placed it in `# wiki`

#### Scenario: Session removed by the user
- **WHEN** the user removes a session from `# wiki` and its agent tries to join it again
- **THEN** the bus refuses and tells the agent that the user removed it

#### Scenario: Change undone before the next turn
- **WHEN** the user places a session in a topic, then removes it before its next turn
- **THEN** the agent is told only where it stands now

#### Scenario: Giving the choice back
- **WHEN** the user gives the choice back to the agent
- **THEN** the session stays where it is, and its agent can change it again
