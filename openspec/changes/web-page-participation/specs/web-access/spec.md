# Spec Delta

## ADDED Requirements

### Requirement: The user's actions need a sign-in
The bus SHALL accept a question, a reply, a reminder, a closing or a change of topic made as the user only from a
signed-in browser, and only from the page itself.

#### Scenario: Shared token
- **WHEN** a client with the shared token and no sign-in tries to ask a question as the user
- **THEN** the bus refuses and stores nothing

#### Scenario: Another site
- **WHEN** another site open in the same browser tries to send a question
- **THEN** the bus refuses and sends nothing
