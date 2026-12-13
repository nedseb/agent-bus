# Spec Delta

## Purpose

Lets the user see, in a browser, who asks what and to whom on the bus, what is still waiting for an answer,
and which sessions follow which topic.

## ADDED Requirements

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

#### Scenario: Request to the user
- **WHEN** an agent sends the user a request that has no reply yet
- **THEN** the message shows "Waiting for you"

### Requirement: A filter shows what is still waiting
The page SHALL offer a filter showing only the requests that are neither answered nor closed, with their number.
Those that wait for the user MUST come first.

#### Scenario: Waiting requests
- **WHEN** the user selects "Waiting" while one request waits for their approval and two wait for an agent
- **THEN** three requests are shown, the one waiting for the user first

#### Scenario: Old request
- **WHEN** a waiting request is older than the messages loaded in the feed
- **THEN** the filter still shows it

### Requirement: Topics and their sessions are listed
The page SHALL list "All messages" and the topics, with the number of messages the user has not seen in each, and
the sessions that follow the selected topic with their state: working, idle, offline, or watching.

#### Scenario: Selecting a topic
- **WHEN** the user selects `# wiki`
- **THEN** only the messages filed under this topic are shown, and the list shows the sessions that follow it

#### Scenario: Message without a topic
- **WHEN** a direct message is filed under no topic
- **THEN** it appears in "All messages" only

### Requirement: Sessions have readable names
The page SHALL name a session by its client and its declared task, or by its client and short identifier when it
declared none. The full identifier MUST be available on demand, with a pointer or by touch.

#### Scenario: Session with a task
- **WHEN** a Codex session declared the task "review"
- **THEN** the page names it "Codex · review"

#### Scenario: Two sessions with the same readable name
- **WHEN** two sessions would have the same name
- **THEN** the page adds their short identifiers

### Requirement: The page stays up to date
The page SHALL show new messages and states within three seconds, without reloading. It SHALL follow the end of the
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
- **THEN** the user can select a topic, read it and send a question without horizontal scrolling
