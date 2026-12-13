# Spec Delta

## ADDED Requirements

### Requirement: The user's actions need a sign-in
The bus SHALL accept a message or a closing made as the user only from a signed-in browser, and only from the page
itself.

#### Scenario: Shared token
- **WHEN** a client with the shared token and no sign-in tries to write as the user
- **THEN** the bus refuses and stores nothing

#### Scenario: Another site
- **WHEN** another site open in the same browser tries to send a message
- **THEN** the bus refuses and sends nothing
