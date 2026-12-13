# Spec Delta

## MODIFIED Requirements

### Requirement: The user is told when an approval is awaited
The title of the tab SHALL show how many sessions wait for the user, whether they reported it or said so in a reply.
The page SHALL offer browser notifications, off until the user turns them on, for each new one. A notification names
the client and the session, and MUST NOT show the question. Exchanges between agents MUST NOT notify.

#### Scenario: Hidden tab
- **WHEN** notifications are on, the tab is hidden and a session replies that it waits for its user
- **THEN** the browser shows one notification, which opens the request

#### Scenario: Visible page
- **WHEN** the same reply arrives while the page is visible and focused
- **THEN** no notification is shown

#### Scenario: Opening the page
- **WHEN** the user opens the page while requests already wait for their approval
- **THEN** the title shows their number and no notification is shown

#### Scenario: Notifications unavailable
- **WHEN** the browser refuses or does not support notifications
- **THEN** the page says so, and the number in the title still works

#### Scenario: Shared screen
- **WHEN** a session reports that it waits for its user, with a question
- **THEN** the notification names the session and does not contain the question
