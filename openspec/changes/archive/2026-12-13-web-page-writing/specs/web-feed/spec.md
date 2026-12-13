# Spec Delta

## ADDED Requirements

### Requirement: Questions to the user come first
The page SHALL show a conversation where an agent waits for a reply of the user with those that wait for an approval,
say that the reply is given here, and count it in the title of the tab. A question that waited for a day without
activity is filed as older.

#### Scenario: Question to the user
- **WHEN** an agent sends the user a request
- **THEN** its conversation is at the top, and the box to reply is under its messages

#### Scenario: Answered
- **WHEN** the user replies
- **THEN** the conversation moves to the recent ones

### Requirement: The user is told of messages for them
When notifications are on, the page SHALL also notify each new message to the user, under the same conditions as for
approvals. The notification names the session, and MUST NOT show the message.

#### Scenario: Reply to a question
- **WHEN** the tab is hidden and a session replies to the user
- **THEN** the browser shows one notification, which opens the conversation
