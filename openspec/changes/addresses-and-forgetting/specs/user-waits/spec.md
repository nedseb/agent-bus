# user-waits Specification

## MODIFIED Requirements

### Requirement: A wait outlives the activity of its session
A wait SHALL stay visible and counted when its session looks offline or is absent, until the user answers or hides it, or
for 30 days.

#### Scenario: Lunch break
- **WHEN** a session has waited for its user for one hour without any activity
- **THEN** the wait is still shown and counted

#### Scenario: Weekend
- **WHEN** a session has waited for its user since Friday evening
- **THEN** on Monday, the wait is still shown first and counted
