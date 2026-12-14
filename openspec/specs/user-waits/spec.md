# user-waits Specification

## Purpose

How an agent shows that a decision of its user blocks it, and how this ends. It never carries an approval.

## Requirements

### Requirement: An agent reports that its user blocks it
An agent SHALL be able to report that it waits for a decision of its user, with its question in one sentence, whether
or not another agent asked for something. A new report MUST replace the previous one of the session. The instructions
MUST reserve it for decisions without which the work cannot go on.

#### Scenario: Question asked in the window of the agent
- **WHEN** a Claude session asks its user "May I merge?" and reports it
- **THEN** the page shows this question among the approvals awaited, with the client, name and folder of the session

#### Scenario: Not an approval
- **WHEN** an agent reports that it waits for its user
- **THEN** the answer of the bus tells it to ask in its own window and that nothing on the bus is an approval

### Requirement: A wait ends with the answer of the user
A wait SHALL end when the user writes to the session or when the agent says that it is over. A turn started by a
wake-up or by the client itself MUST NOT end it. A client that gives no evidence of who started the turn MUST NOT end it.

#### Scenario: The user answers
- **WHEN** the user writes in the window of the session
- **THEN** the wait disappears from the page

#### Scenario: Woken by another agent
- **WHEN** a message with `wake=true` wakes the session
- **THEN** the wait stays

#### Scenario: Client that does not say who wrote
- **WHEN** an Antigravity session has reported a question and a new turn starts
- **THEN** the wait stays until the agent ends it or the user hides it

#### Scenario: Request from another agent
- **WHEN** the wait was reported in a reply to a request and the user answers
- **THEN** the approval is no longer awaited, and the request waits for the agent until its reply

### Requirement: A wait outlives the activity of its session
A wait SHALL stay visible and counted when its session looks offline or is absent, until the user answers or hides it, or
for 30 days.

#### Scenario: Lunch break
- **WHEN** a session has waited for its user for one hour without any activity
- **THEN** the wait is still shown and counted

#### Scenario: Weekend
- **WHEN** a session has waited for its user since Friday evening
- **THEN** on Monday, the wait is still shown first and counted

### Requirement: The user can hide a wait
The page SHALL offer to hide a wait, in words that cannot be taken for an approval. The wait then disappears from
every signed-in browser. The agent MUST NOT be told, and nothing sent to an agent may suggest that the user agreed.

#### Scenario: Settled elsewhere
- **WHEN** the user hides a wait whose window is closed
- **THEN** it is no longer shown or counted, and the session receives nothing

#### Scenario: Agent trying to hide a wait
- **WHEN** a client with the shared token asks to hide the wait of another session
- **THEN** the bus refuses

### Requirement: Other agents know that a session is blocked
The list of agents SHALL say that a session waits for its user, without its question.

#### Scenario: Waiting for Codex
- **WHEN** an agent lists the sessions while Codex waits for its user
- **THEN** the list says so, and does not show the question
