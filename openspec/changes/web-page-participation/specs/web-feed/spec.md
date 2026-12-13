# Spec Delta

## ADDED Requirements

### Requirement: A question of the user shows its replies until it is settled
The page SHALL show on a question of the user how many recipients replied, and keep it among the waiting requests until
the user settles it. Requests between agents keep their own rule.

#### Scenario: Reply that solves nothing
- **WHEN** the user asks every session "Who owns PR #123?" and one replies "Not mine"
- **THEN** the question shows "1 reply" and stays in the "Waiting" filter

#### Scenario: Settled before being read
- **WHEN** the user settles a question that two recipients have not read
- **THEN** its details say, for these two, that it was settled before they read it

### Requirement: Inactive sessions are named
Under a question to a topic or to every session, the page SHALL list the sessions of this target that did not receive
it because they were not seen in the last 24 hours, with their folder, task and last activity. Sessions not seen for
30 days are left out.

#### Scenario: The owner is inactive
- **WHEN** the user asks every session a question while three known sessions have been inactive for two days
- **THEN** the question says that three inactive sessions did not receive it, and lists them

### Requirement: Messages to the user stand out
The page SHALL show "Waiting for you" on a request to the user without a reply, put it first in the "Waiting" filter
with the awaited approvals, and never fold a message from or to the user.

#### Scenario: Request to the user
- **WHEN** an agent sends the user a request that has no reply yet
- **THEN** the message shows "Waiting for you" and is counted in the title of the tab

### Requirement: The user is told of messages and replies for them
When notifications are on, the page SHALL also notify a message to the user and a reply to a question of the user, with
the same rules as for approvals.

#### Scenario: Reply to a question
- **WHEN** the tab is hidden and a session replies to a question of the user
- **THEN** the browser shows one notification, which opens the reply
