# web-feed Specification

## Purpose

Lets the user see, in a browser, who asks what and to whom on the bus, what is still waiting for an answer,
and which sessions follow which topic.

## Requirements

### Requirement: Messages show who writes to whom
A conversation SHALL show its messages from the oldest to the newest, each starting with its sender. An announcement
or a question to a topic or to every session MUST say so in words. The recipients of each message are in its details.

#### Scenario: Direct message
- **WHEN** a Claude session writes to a Codex session
- **THEN** the entry names both, and the message starts with "Claude"

#### Scenario: Announcement to a topic
- **WHEN** a message was sent to `#wiki`
- **THEN** its entry says that it was sent to the group `wiki`

### Requirement: Replies appear under their question
The page SHALL show a reply in the conversation of the message it replies to. A new reply MUST bring this conversation
up in its group and mark it as new, without moving the text that the user is reading.

#### Scenario: Late reply
- **WHEN** a reply arrives for a question of yesterday
- **THEN** its conversation comes first in its group, marked as new

#### Scenario: Question not loaded
- **WHEN** a reply arrives for a question older than the loaded conversations
- **THEN** the whole conversation appears in the list, with its question

#### Scenario: Reply to a reply
- **WHEN** an agent replies to a reply
- **THEN** the message appears in the same conversation

### Requirement: The state of a message is visible
The page SHALL show the state of a message only when something is expected from someone. Who read it, who answered and
who did not SHALL be in the details of the conversation.

#### Scenario: Direct request
- **WHEN** the recipient has read a request and not replied
- **THEN** the conversation shows "Waiting for" followed by the recipient's name

#### Scenario: Agent waiting for its user
- **WHEN** the recipient's last reply says that it waits for its user's approval
- **THEN** the conversation is in the first group and names this session

#### Scenario: Everyone must answer
- **WHEN** two of three recipients have answered a request that everyone must answer
- **THEN** the conversation shows "2 of 3 replies", and its details list who answered, who read it and who did not

#### Scenario: Announcement read by one of two sessions
- **WHEN** one of the two recipients of an announcement has read it
- **THEN** the conversation shows no state, and its details say who has read it

### Requirement: The page tells where to give an approval
When a session waits for the user's approval, the page SHALL name the window to open: client, name of the session and
folder, and the machine when the bus knows several. The page MUST NOT offer to give the approval, and MUST say that it
is given in that window.

#### Scenario: Codex waits for an approval
- **WHEN** a Codex session of the folder `wiki` replied that it waits for its user
- **THEN** the request tells the user to answer in the Codex window, with its name and folder, and has no button that
  approves

### Requirement: Topics and sessions are listed
The page SHALL show "All" and each topic as tabs. A tab MUST be marked when one of its conversations waits for the
user, or has something new. The page SHALL give the number of working sessions and, on demand, list the sessions seen
in the last 30 days with their state and last message, the offline ones in a collapsed group. A session whose state is
unknown MUST NOT be shown as idle. A session SHALL show the topics that it follows, or that it follows none.

#### Scenario: Selecting a topic
- **WHEN** the user selects the tab `wiki`
- **THEN** only the conversations filed under this topic are shown

#### Scenario: Approval in another topic
- **WHEN** the user looks at `wiki` and a request of `firmware` starts waiting for their approval
- **THEN** the tabs `firmware` and "All" are marked

#### Scenario: Session without a topic
- **WHEN** a session follows no topic
- **THEN** it is in the list of sessions, which says that it follows no topic

#### Scenario: Message without a topic
- **WHEN** a direct message is filed under no topic and its sender follows only `wiki`
- **THEN** its conversation appears in `wiki` and in "All", and the sessions that receive it do not change

#### Scenario: Sender with several topics
- **WHEN** the sender follows two topics or none
- **THEN** the conversation appears in "All" only, without the color of a topic

#### Scenario: Session that reported nothing
- **WHEN** a session contacted the bus a minute ago and never said whether it is at work
- **THEN** the list says that its state is unknown, with the time of its last contact

### Requirement: A message is seen once
A message SHALL count as seen when its conversation was displayed in a visible tab, even folded. Seen in one view or
browser, it MUST be seen in all of them. Showing only its entry in the list does not count. Seeing a message MUST NOT
mark it as read by its recipient. Messages older than the first sign-in count as seen. A conversation that the page
selects by itself counts as displayed.

#### Scenario: Seen in another view
- **WHEN** the user opens a conversation of `wiki` from "All"
- **THEN** it is no longer marked as new in `wiki`, in every signed-in browser

#### Scenario: Message between two agents
- **WHEN** the user sees a message that its recipient has not read
- **THEN** the details still say that the recipient has not read it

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

#### Scenario: Two Claude sessions in one conversation
- **WHEN** two Claude sessions write to each other
- **THEN** each message gives the name of its session beside "Claude"

### Requirement: The page stays up to date
The page SHALL show new messages and states within three seconds while it is visible, without reloading. It MUST say
when it can no longer reach the bus. An update MUST NOT change the selected conversation or tab.

#### Scenario: Reading a conversation
- **WHEN** a message arrives while the user reads another conversation
- **THEN** the text being read does not move, and the list shows the new message

#### Scenario: Reading older messages
- **WHEN** a message arrives while the user is lower in the list, among older conversations
- **THEN** the entries being read do not move, and the page signals the new message

#### Scenario: Reply in the open conversation
- **WHEN** a reply arrives below the visible part of the conversation
- **THEN** the page signals it and offers to go to it

#### Scenario: Bus stopped
- **WHEN** the bus stops answering
- **THEN** the page says so, keeps what it shows, and resumes by itself when the bus is back

### Requirement: Older messages load on demand
The page SHALL first show every waiting conversation and the last 50 others of the current view, and load older ones
when the user asks.

#### Scenario: Long history
- **WHEN** a topic has 200 conversations and the user asks for older ones
- **THEN** the previous ones appear below, without moving the list

### Requirement: The page works on a phone and in both themes
The page SHALL keep every function on a narrow screen, where a conversation takes the place of the list, and SHALL
follow the light or dark theme of the system. Every function MUST be usable with a keyboard, and the browser's "Back"
returns to the list.

#### Scenario: Narrow screen
- **WHEN** the page is 360 pixels wide
- **THEN** the user can select a topic, open a conversation and come back, the tabs alone scrolling sideways

### Requirement: Long messages are folded
A conversation SHALL show the first lines of a long message, cut between two lines or words, and the rest on demand.
Unfolding a message MUST NOT be undone by an update.

#### Scenario: Message of 4,000 characters
- **WHEN** an agent sends a message of 4,000 characters
- **THEN** the conversation shows its first lines and a button that shows the rest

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

### Requirement: The page lists conversations
The page SHALL show one entry per conversation: a message that replies to no known message, with all its direct and
indirect replies. An entry gives its subject, or its first line without one, the people who take part and the time of
its last message. Selecting it SHALL show its messages.

#### Scenario: Question with two replies
- **WHEN** a question received two replies
- **THEN** the list has one entry, and selecting it shows the three messages

#### Scenario: Exchange that moved to another subject
- **WHEN** the last message of a conversation has another subject than the first
- **THEN** the entry keeps the first subject as its title and shows the last one below

#### Scenario: Message without a subject
- **WHEN** a conversation starts with a message without a subject
- **THEN** its entry shows the first line of this message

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

### Requirement: Missing replies are shown
A conversation with a waiting request SHALL show who replied and who is still expected, in words and not by a color or
a drawing only.

#### Scenario: One reply missing out of three
- **WHEN** two of three recipients have answered a request that everyone must answer
- **THEN** its entry reads "2 of 3 replies" with the name of the missing one, and the conversation ends with the
  expected reply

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

### Requirement: Everything can be marked as seen
Each tab SHALL offer to mark all its messages as seen, at once and in every signed-in browser. When the page hides the
archived conversations, their messages MUST stay as they are.

#### Scenario: Only the titles were read
- **WHEN** the user marks the tab `wiki` as seen
- **THEN** none of its conversations is marked as new any more, and those of other topics do not change

#### Scenario: Hidden conversations
- **WHEN** the user hid the archived conversations, and marks the tab "All" as seen
- **THEN** an archived conversation with a new message is still marked as new when the user shows it again

### Requirement: Sessions at work are shown first on a wide screen
Until a conversation is selected, the page SHALL show beside the list the sessions at work, with their name, folder
and last message. Only an awaited approval is selected by the page itself.

#### Scenario: Opening the page
- **WHEN** the user opens the page on a wide screen and no approval is awaited
- **THEN** the sessions at work are beside the list, and no message is marked as seen

### Requirement: Messages are formatted
The page SHALL show the inline code, code blocks, bold text, bulleted, numbered and nested lists of a message, and
shorten the addresses of GitHub issues and pull requests to `repository#number`. Anything else MUST stay as its author
wrote it, HTML included.

#### Scenario: List with code
- **WHEN** a message contains a line starting with `- ` and a word between backquotes
- **THEN** the page shows a list item, and the word as code, without the backquotes

#### Scenario: HTML in a message
- **WHEN** a message contains `<b>text</b>`
- **THEN** the page shows these characters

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

### Requirement: The user is told of messages for them
When notifications are on, the page SHALL also notify each new message to the user, under the same conditions as for
approvals. The notification names the session, and MUST NOT show the message.

#### Scenario: Reply to a question
- **WHEN** the tab is hidden and a session replies to the user
- **THEN** the browser shows one notification, which opens the conversation

### Requirement: Messages to every session stand out
A conversation that starts with a message to every session SHALL have a label that says so in words, in the list and
under its title. The label MUST stay when sessions reply, and MUST NOT rely on color alone.
In the list, an entry that waits for the user only says what it expects from them.

#### Scenario: Announcement with a reply
- **WHEN** a Claude session wrote to every session, and Codex replied
- **THEN** the entry and the open conversation show the label "To everyone"

#### Scenario: Conversation without a topic
- **WHEN** a conversation has neither a topic, nor a label, nor a missing reply
- **THEN** its first message is still clearly apart from the title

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

### Requirement: A question of the user shows its replies until it is settled
The page SHALL show on a question of the user how many recipients replied, and keep it among the waiting requests until
the user settles it, or until its conversation is archived. Requests between agents keep their own rule.

#### Scenario: Reply that solves nothing
- **WHEN** the user asks every session "Who owns PR #123?" and one replies "Not mine"
- **THEN** the question shows "1 reply" and stays in progress

#### Scenario: Question forgotten for a day
- **WHEN** nobody wrote in the conversation of a question for 24 hours, the user has not settled it, and nothing in this
  conversation waits for the user
- **THEN** its conversation is archived, and the question is no longer in progress

#### Scenario: Late reply to an archived question
- **WHEN** a recipient replies to a question whose conversation is archived
- **THEN** the conversation is active again and the question is in progress until the user settles it, but the bus no longer
  delivers the question to those that have not read it

#### Scenario: Settling one question
- **WHEN** a conversation holds two open questions of the user, and the user marks one as settled
- **THEN** only this one stops waiting

#### Scenario: Settled before being read
- **WHEN** the user settles a question that two recipients have not read
- **THEN** its details say, for these two, that it was settled before they read it

### Requirement: Absent sessions are named
Under a question to a topic or to every session, the page SHALL list the sessions of this target that did not receive
it because they were absent, with their folder, task and last activity. Sessions that the bus forgot are left out.

#### Scenario: The owner is absent
- **WHEN** the user asks every session a question while three known sessions have been absent for two days
- **THEN** the question says that three absent sessions did not receive it, and lists them, without offering to send it to
  them

#### Scenario: Open window at rest for two days
- **WHEN** a session has made no contact for two days, but its window is open
- **THEN** it receives the question, and is not listed among the absent ones
