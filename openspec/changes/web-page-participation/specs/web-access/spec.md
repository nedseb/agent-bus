# Spec Delta

## ADDED Requirements

### Requirement: Reminders and topics need a sign-in
The bus SHALL accept a reminder or a change of topic made as the user only from a
signed-in browser, and only from the page itself.

#### Scenario: Shared token
- **WHEN** a client with the shared token and no sign-in tries to change the topic of a session as the user
- **THEN** the bus refuses and stores nothing

#### Scenario: Another site
- **WHEN** another site open in the same browser tries to send a reminder
- **THEN** the bus refuses and sends nothing
