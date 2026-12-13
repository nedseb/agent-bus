# Spec Delta

## ADDED Requirements

### Requirement: A question of the user shows its replies until it is settled
The page SHALL show on a question of the user how many recipients replied, and keep it among the waiting requests until
the user settles it. Requests between agents keep their own rule.

#### Scenario: Reply that solves nothing
- **WHEN** the user asks every session "Who owns PR #123?" and one replies "Not mine"
- **THEN** the question shows "1 reply" and stays in progress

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
