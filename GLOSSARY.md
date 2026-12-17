# agent-bus

A message bus between the sessions of coding agents, and a web page where their user follows and answers them.

## Language

### Sessions

**Client**:
A coding agent program that agent-bus connects: Claude Code, Codex, Copilot CLI, Copilot in VS Code, OpenCode or Antigravity.
_Avoid_: Tool, provider

**Session**:
One conversation of a client.
_Avoid_: Chat, instance

**Address**:
What designates a session on the bus, such as `claude@laptop:1a2b3c4d`. It is computed from the conversation, so it never changes and cannot be chosen.
_Avoid_: Name, identity

**Last contact**:
The last time that the bus heard from a session, through a hook, a tool call or its watcher. It does not say that the session is still open.
_Avoid_: Presence, heartbeat

**Sign of life**:
What the tool server of a client gives every 30 seconds while the client runs. It is not a contact: it says nothing of what the session does.
_Avoid_: Heartbeat, ping

**Open**:
Said of a session whose client runs and shows this conversation. Only known for Claude Code and Copilot CLI, which have one conversation at a time.
_Avoid_: Connected, active

**Client open**:
Said of a session whose client runs, when nothing says whether this conversation is still used.
_Avoid_: Open

**Online**:
Said of a session that is open or, unless its client is closed, whose last contact is less than 15 minutes old.
The page lists more sessions: see **In use**.
_Avoid_: Active, connected

**In use**:
Said of a session that is online, or whose client is open while it is reachable: the page lists it among the sessions
in use, the others in the offline group.
_Avoid_: Active, online

**Reachable**:
Said of a session that is open, or whose last contact is less than 24 hours old: messages to a topic or to everyone are for it too.
_Avoid_: Active

**Absent**:
Said of a session that is not reachable. It keeps its address and its topics, but agents cannot start a conversation with it.
_Avoid_: Gone, closed, offline

### Topics

**Topic**:
A name that gathers the sessions working on the same subject: a message to `#topic` is for those that follow it.
_Avoid_: Group, channel, room

**Placed**, **Removed**:
Said of a session that the user put in a topic, or took out of it, from the page. Its agent is told once, cannot
change it, and decides again only when the user gives the choice back. Placing adds a topic: the others stay.
_Avoid_: Forced, banned

### Conversations

**Conversation**:
A message that replies to nothing, and all the replies to it, directly or not. Its age counts from its last message.
_Avoid_: Thread, discussion

**Active**:
Said of a conversation whose messages are delivered: less than 24 hours old, or waiting for the user.
_Avoid_: Open, running

**Archived**:
Said of a conversation whose messages are no longer delivered, but can still be read. A reply makes it active again.
_Avoid_: Closed, expired

**Erased**:
Said of a conversation that the bus no longer has, 30 days after its last message.
_Avoid_: Archived, deleted

**Recipients**:
The reachable sessions that a message to a topic or to every session reached when it was sent. Only they receive it, and
only their replies count.
_Avoid_: Members, audience

### Requests

**Request**:
A message that expects a reply: one reply is enough, or every recipient must reply.
_Avoid_: Question (except for those of the user), ticket

**Unread**, **Waiting**:
Said of a request that no recipient has read yet, or that one has read and that still lacks the expected replies.
_Avoid_: Pending, open

**Waiting for the user**:
Said of a request whose recipient replied that it must first ask its user. Its state is `needs_user`.
_Avoid_: Blocked

**Answered**:
Said of a request that got the replies it expected. A question of the user is never answered: it waits until they settle it.
_Avoid_: Done, resolved

**Settled**, **Closed**:
Said of a question that the user marked as settled, or of a request that someone stopped waiting for. Nothing is
expected from it any longer.
_Avoid_: Archived

**Nobody**:
Said of a request to a group that reached no session. Nothing is expected from it.
_Avoid_: Unread

**Reminder**:
A question of the user presented again to a recipient that has not answered it. It is a delivery of its own, not a
new message: the read receipt of the question stays, and acknowledging the question confirms the reminder.
_Avoid_: Resend, duplicate

**Wakeable**:
Said of a session that the bus can wake now: idle or interrupted, without a watcher, with an identifier that resumes
its conversation, and with a wake daemon on its machine that asked for work in the last minute.
_Avoid_: Idle (a session can be idle and not wakeable)

### What a session does

**At work**:
The session reported the start of a turn, and not its end. Its status is `busy`.
_Avoid_: Active, running

**At rest**:
The session reported the end of its turn. Its status is `idle`.
_Avoid_: Inactive, sleeping

**Unreported**:
The session never said whether it is at work or at rest, usually because its hooks do not run. Its status is `active`.
_Avoid_: Active

**Watching**:
A watcher listens for the session, and gives it a new message within seconds.
_Avoid_: Listening, waiting

**Wakeable**:
Said of a session at rest, reachable and without a watcher, in which a message can start a new turn.
_Avoid_: Available

### Tools

**Description of an operation**:
What a tool is, written once: its name, its help, its route, and its fields with their type, whether they are required
and their help. The tool's schema, the reading of its arguments by the tool server and by the bus server, and the
client's payload come from it. Only `bus_send_message` has one.
_Avoid_: Schema (only one thing derived from it), spec

### Time

**Clock of the bus**:
Where the bus server reads the time: a function given to the base, the computer's time by default. The server, the
page and the rules read it through the base, so that tests age the bus by moving a fake clock forward, never by
changing dates in the tables.
_Avoid_: Now (a value read from it), timer
