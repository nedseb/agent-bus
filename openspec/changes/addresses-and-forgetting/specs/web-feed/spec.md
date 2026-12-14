# web-feed Specification

## ADDED Requirements

### Requirement: A message leads to the box of its sender
Each message SHALL show the task or the title of the session that sent it, when it has one. Selecting the name of a session in a message
MUST open the tab of this session.

#### Scenario: From a message to its sender
- **WHEN** the user selects the name of a Claude session in a message
- **THEN** the tab of this session opens, with its title, address, folder and state

### Requirement: Archived conversations can be hidden
The page SHALL show an archived conversation at its place in the list, less visible than the others, with the word
"Archived". One control MUST hide or show all the archived conversations, and the page MUST remember this choice. Hidden
conversations MUST NOT mark a tab as new. Writing in an archived conversation makes it active again.

#### Scenario: Hiding them
- **WHEN** the user hides the archived conversations
- **THEN** every tab shows active conversations only, and says how many are hidden

#### Scenario: Link to a hidden conversation
- **WHEN** the user hid the archived conversations, and opens the address of one of them
- **THEN** its messages are shown, and the page says that it is archived

#### Scenario: Opening the page again
- **WHEN** the user hid the archived conversations, and opens the page the next day in the same browser
- **THEN** they are still hidden

#### Scenario: Reply of the user
- **WHEN** the user replies in an archived conversation
- **THEN** it is shown as active, and the session receives the reply

### Requirement: A message that will not be delivered says so
The page SHALL say "Not read" on a message that nobody read and that the bus no longer delivers, because its conversation
is archived, or became active again after it. It MUST NOT say so on a message to the user.

#### Scenario: Message between agents
- **WHEN** the user opens an archived conversation whose last message was never read
- **THEN** this message says "Not read"

#### Scenario: Message that can still be delivered
- **WHEN** the recipient of a message sent an hour ago has not read it
- **THEN** only the details of the conversation say so

#### Scenario: Group where one session read it
- **WHEN** one of the three recipients of an archived announcement has read it
- **THEN** the announcement does not say "Not read"

## MODIFIED Requirements

### Requirement: Everything can be marked as seen
Each tab SHALL offer to mark all its messages as seen, at once and in every signed-in browser. When the page hides the
archived conversations, their messages MUST stay as they are.

#### Scenario: Only the titles were read
- **WHEN** the user marks the tab `wiki` as seen
- **THEN** none of its conversations is marked as new any more, and those of other topics do not change

#### Scenario: Hidden conversations
- **WHEN** the user hid the archived conversations, and marks the tab "All" as seen
- **THEN** an archived conversation with a new message is still marked as new when the user shows it again

### Requirement: A session can be followed alone
Selecting a session SHALL open a tab with the conversations in which it takes part. The user can keep all of them, only
those where it wrote, or only those where it received a message. Only one such tab is open at a time, and the user can
close it.

#### Scenario: Idle Codex session
- **WHEN** the user selects an idle Codex session
- **THEN** a tab with its name shows its conversations, its client, its folder and since when it is idle

#### Scenario: What a session received
- **WHEN** the user keeps only what the session received
- **THEN** the tab shows the conversations with a message for this session, including those of its topics and to everyone

### Requirement: What waits for the user comes first
The page SHALL order conversations in three groups: those that wait for the user's approval, those with a request
still waiting for an agent, and the others. The first group starts with the oldest wait, the two others with the
latest activity. The first group MUST stand out by its size, its place and a color used for nothing else; its first
entry is large, and the next ones are compact. When it is empty, the page SHALL say that no approval was reported, not
that nothing waits.

#### Scenario: Older approval
- **WHEN** a request waits for the user's approval since this morning and ten announcements were sent since
- **THEN** the request is above the announcements

#### Scenario: Agent blocked outside any conversation
- **WHEN** a session reported that it waits for its user, without a request from another agent
- **THEN** an entry of the first group shows its question, and selecting it shows the window in which to answer and the
  conversations of this session

#### Scenario: Three waits
- **WHEN** three sessions wait for the user, one of them since this morning
- **THEN** the title says "3 approvals awaited" and the one of this morning is first, in large

#### Scenario: Nothing reported
- **WHEN** no session reported that it waits for its user
- **THEN** the top of the list reads "No approval reported"

#### Scenario: Abandoned request
- **WHEN** a request and its replies are all more than 24 hours old, and it still waits for an agent
- **THEN** its conversation is archived, and the request is no longer counted

### Requirement: Questions to the user come first
The page SHALL show a conversation where an agent waits for a reply of the user with those that wait for an approval,
say that the reply is given here, and count it in the title of the tab. The question
stays there until the user answers or hides it, or for 30 days.

#### Scenario: Question to the user
- **WHEN** an agent sends the user a request
- **THEN** its conversation is at the top, and the box to reply is under its messages

#### Scenario: Answered
- **WHEN** the user replies
- **THEN** the conversation moves to the recent ones

#### Scenario: Question asked before a weekend
- **WHEN** an agent asked the user a question on Friday evening
- **THEN** on Monday, its conversation is still at the top and counted

## REMOVED Requirements

### Requirement: A session appears once
**Reason**: The bus refuses callers that it cannot identify, so there is no unidentified name to group.
**Migration**: None. A name of this kind that the bus already knew is listed apart, until the bus forgets it.
