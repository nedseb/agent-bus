# web-feed Specification

## Purpose

Lets the user see, in a browser, who asks what and to whom on the bus, what is still waiting for an answer,
and which sessions follow which topic.

## Requirements

### Requirement: Messages show who writes to whom
The page SHALL show messages from the oldest to the newest, each starting with its sender and its recipient.
Messages to a topic or to every session MUST be marked by the word "everyone" as well as by a color.

#### Scenario: Direct message
- **WHEN** a Claude session writes to a Codex session
- **THEN** the message starts with the two session names, in the order sender → recipient

#### Scenario: Announcement to a topic
- **WHEN** a message was sent to `#wiki`
- **THEN** its recipient reads "everyone in # wiki", in a color that direct messages do not use

### Requirement: Replies appear under their question
The page SHALL show a reply indented under the message it replies to. A new reply to an old question MUST NOT
move the question: the page signals it instead.

#### Scenario: Late reply
- **WHEN** a reply arrives for a question that is above the visible part of the feed
- **THEN** the question keeps its place and the page offers to go to the new reply

#### Scenario: Question not loaded
- **WHEN** a reply is shown and its question is older than the loaded messages
- **THEN** the reply appears at its own date and says which message it replies to

### Requirement: The state of a message is visible
The page SHALL show on each message whether it was read, and on each request what it is waiting for.

#### Scenario: Direct request
- **WHEN** the recipient has read a request and not replied
- **THEN** the message shows "Waiting for" followed by the recipient's name

#### Scenario: Agent waiting for its user
- **WHEN** the recipient's last reply says that it waits for its user's approval
- **THEN** the message shows that this session is waiting for the user's approval

#### Scenario: Everyone must answer
- **WHEN** two of three recipients have answered a request that everyone must answer
- **THEN** the message shows "2 of 3 answered", and its details list who answered, who read it and who did not

### Requirement: The page tells where to give an approval
When a session waits for the user's approval, the page SHALL name the window to open: client, machine, folder and
declared task. The page MUST NOT offer to give the approval, and MUST say that it is given in that window.

#### Scenario: Codex waits for an approval
- **WHEN** a Codex session of the folder `wiki` replied that it waits for its user
- **THEN** the request shows its client, machine, folder and task, and no button that approves

### Requirement: A filter shows what is still waiting
The page SHALL offer a filter showing only the requests that are neither answered nor closed, with their number.
Those that wait for the user's approval MUST come first. Requests without any activity for 24 hours SHALL be in a
collapsed "Older" group, outside this number. The bus MUST NOT close a request by itself.

#### Scenario: Waiting requests
- **WHEN** the user selects "Waiting" while one request waits for their approval and two wait for an agent
- **THEN** three requests are shown, the one waiting for the user first

#### Scenario: Request not loaded in the feed
- **WHEN** a waiting request is older than the messages loaded in the feed
- **THEN** the filter still shows it

#### Scenario: Abandoned request
- **WHEN** a request and its replies are all more than 24 hours old and it is still waiting
- **THEN** it is in the "Older" group and is not counted among the waiting requests

### Requirement: Topics and sessions are listed
The page SHALL list "All messages" and the topics, with the number of messages the user has not seen in each. A topic
SHALL show the sessions that follow it, and "All messages" every session, including those that follow no topic. Only
sessions seen in the last 30 days are listed, with the offline ones in a collapsed group. Each session shows its state:
working, idle, offline, or watching.

#### Scenario: Selecting a topic
- **WHEN** the user selects `# wiki`
- **THEN** only the messages filed under this topic are shown, and the list shows the sessions that follow it

#### Scenario: Session without a topic
- **WHEN** a session follows no topic and the user selects "All messages"
- **THEN** the session is listed, and the page says that it follows no topic

#### Scenario: Message without a topic
- **WHEN** a direct message is filed under no topic
- **THEN** it appears in "All messages" only

### Requirement: A message is seen once
A message SHALL count as seen when it was displayed in a visible tab. Seen in one view or browser, it MUST be seen in
all of them. Seeing a message MUST NOT mark it as read by its recipient. Messages older than the first sign-in count
as seen.

#### Scenario: Seen in another view
- **WHEN** the user sees a message of `# wiki` in "All messages"
- **THEN** the number of unseen messages of `# wiki` decreases, in every signed-in browser

#### Scenario: Message between two agents
- **WHEN** the user sees a message that its recipient has not read
- **THEN** the message still shows "Not read yet"

### Requirement: Sessions have readable names
The page SHALL name a session by its declared task, or by the title of its conversation, or by its client, folder and
the time when the bus first saw it when it has neither, always with its client. The full identifier MUST be available
on demand, with a pointer or by touch.

#### Scenario: Session with a title
- **WHEN** a Codex session without a declared task has the title "Review of the installer"
- **THEN** the page names it "Review of the installer", with "Codex" and its folder

#### Scenario: Session with a task
- **WHEN** this session declares the task "review"
- **THEN** the page names it "review"

#### Scenario: Two sessions with the same readable name
- **WHEN** two sessions would have the same name
- **THEN** the page adds when the bus first saw each of them

### Requirement: The page stays up to date
The page SHALL show new messages and states within three seconds while it is visible, without reloading. It SHALL follow the end of the
feed unless the user scrolled up, and MUST say when it can no longer reach the bus.

#### Scenario: Reading older messages
- **WHEN** a message arrives while the user is reading higher in the feed
- **THEN** the text being read does not move, and the page signals the new message

#### Scenario: Bus stopped
- **WHEN** the bus stops answering
- **THEN** the page says so, keeps what it shows, and resumes by itself when the bus is back

### Requirement: Older messages load on demand
The page SHALL first show the last 200 messages of the current view and load older ones when the user asks.

#### Scenario: Long history
- **WHEN** a topic has 500 messages and the user asks for older ones
- **THEN** the previous messages appear above, without moving the text being read

### Requirement: The page works on a phone and in both themes
The page SHALL keep every function on a narrow screen, where the list of topics becomes a menu, and SHALL follow the
light or dark theme of the system. Every function MUST be usable with a keyboard.

#### Scenario: Narrow screen
- **WHEN** the page is 360 pixels wide
- **THEN** the user can select a topic, read it and use the "Waiting" filter without horizontal scrolling

### Requirement: Long messages are folded
The page SHALL show the sender, the recipient, the subject and the first lines of a long message, and the rest on
demand. Unfolding a message MUST NOT be undone by an update.

#### Scenario: Message of 4,000 characters
- **WHEN** an agent sends a message of 4,000 characters
- **THEN** the feed shows its first lines and a button that shows the rest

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

### Requirement: The page speaks French and English
The page SHALL use French when it is the browser's preferred language of the two, and English otherwise. Messages,
subjects and tasks MUST be shown as their authors wrote them.

#### Scenario: French browser
- **WHEN** a browser set to French opens the page
- **THEN** the labels, states, dates and errors of the page are in French, and a message written in English stays so
