# Spec Delta

## ADDED Requirements

### Requirement: A question of the user shows its replies until it is settled
The page SHALL show on a question of the user how many recipients replied, and keep it among the waiting requests until
the user settles it, or until its conversation is archived. Requests between agents keep their own rule.

#### Scenario: Reply that solves nothing
- **WHEN** the user asks every session "Who owns PR #123?" and one replies "Not mine"
- **THEN** the question shows "1 reply" and stays in progress

#### Scenario: Question forgotten for a day
- **WHEN** nobody wrote in the conversation of a question for 24 hours, the user has not settled it, and nothing in this
  conversation waits for the user
- **THEN** its conversation is archived, and the question is no longer in progress

#### Scenario: Late reply to an archived question
- **WHEN** a recipient replies to a question whose conversation is archived
- **THEN** the conversation is active again and the question is in progress until the user settles it, but the bus no longer
  delivers the question to those that have not read it

#### Scenario: Settling one question
- **WHEN** a conversation holds two open questions of the user, and the user marks one as settled
- **THEN** only this one stops waiting

#### Scenario: Settled before being read
- **WHEN** the user settles a question that two recipients have not read
- **THEN** its details say, for these two, that it was settled before they read it

### Requirement: Absent sessions are named
Under a question to a topic or to every session, the page SHALL list the sessions of this target that did not receive
it because they were absent, with their folder, task and last activity. Sessions that the bus forgot are left out.

#### Scenario: The owner is absent
- **WHEN** the user asks every session a question while three known sessions have been absent for two days
- **THEN** the question says that three absent sessions did not receive it, and lists them, without offering to send it to
  them

#### Scenario: Open window at rest for two days
- **WHEN** a session has made no contact for two days, but its window is open
- **THEN** it receives the question, and is not listed among the absent ones
