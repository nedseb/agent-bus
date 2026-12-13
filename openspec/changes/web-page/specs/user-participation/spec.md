# Spec Delta

## Purpose

Lets the user take part in the exchanges from the page: ask, reply, wake idle sessions and correct topics, without
any agent being able to speak in their name or to take their message for an approval.

## ADDED Requirements

### Requirement: The name of the user is reserved
The bus SHALL reserve the name `user`, whatever its letter case or surrounding spaces. It MUST refuse any request
made with the shared token that writes, registers, reads messages or changes topics under this name.

#### Scenario: Agent writing as the user
- **WHEN** a client with the shared token sends a message from `User`
- **THEN** the bus refuses it and stores nothing

#### Scenario: Agent reading the user's messages
- **WHEN** a client with the shared token asks for the inbox of `user`
- **THEN** the bus refuses, and the messages stay unread

### Requirement: Agents can write to the user
Agents SHALL be able to send messages and requests to `user`. The page MUST signal those the user has not seen, and
they count as read once the page has shown them.

#### Scenario: Question to the user
- **WHEN** an agent sends a request to `user` and the user replies from the page
- **THEN** the agent receives the reply and the request becomes answered

### Requirement: The user can ask a question
The page SHALL send a question to the selected topic by default, or to a session or every session chosen by the user.
A question always expects a reply.

#### Scenario: Who owns this PR
- **WHEN** the user asks `# wiki` "Who owns PR #123?" and one session replies
- **THEN** every active session of the topic received it, and the question shows who answered

#### Scenario: Everyone must answer
- **WHEN** the user checks "everyone must answer" for a topic
- **THEN** the question stays open until each recipient has answered

#### Scenario: Nobody active
- **WHEN** the chosen topic has no active session
- **THEN** the page says before sending that nobody will receive the question

### Requirement: The user can reply and close
The page SHALL let the user reply to a message, which answers its sender without expecting a reply, and close a
request that is still waiting.

#### Scenario: Closing a request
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
The bus SHALL wake only sessions that the page announced and that can still be woken when the question is sent. A
session is wakeable when it uses Claude Code or Codex, is idle, has no active watcher, was seen in the last 24 hours,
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
which of the three applies.

#### Scenario: Session removed by the user
- **WHEN** the user removes a session from `# wiki` and its agent tries to join it again
- **THEN** the bus refuses and tells the agent that the user removed it

#### Scenario: Giving the choice back
- **WHEN** the user gives the choice back to the agent
- **THEN** the session stays where it is, and its agent can change it again
