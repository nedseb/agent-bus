# Spec Delta

## ADDED Requirements

### Requirement: Absent sessions are named under requests of agents
Under a request of an agent to a topic or to every session, the page SHALL list the sessions of this target that did not
receive it because they were absent, as under the questions of the user.

#### Scenario: Review asked to a topic
- **WHEN** an agent asks `#review` for a review while one member has been absent for two days
- **THEN** the request says that this session did not receive it, with its folder and last activity

### Requirement: A request that nobody received says so
The page SHALL say "Nobody received it" on a request to a group that reached no session, instead of a state that waits.

#### Scenario: Everybody absent
- **WHEN** the user asks a topic whose members are all absent
- **THEN** the question says "Nobody received it", and lists the absent sessions
