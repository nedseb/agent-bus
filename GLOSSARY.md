# agent-bus

A message bus between the sessions of coding agents, and a web page where their user follows and answers them.

## Language

### Sessions

**Client**:
A coding agent program that agent-bus connects: Claude Code, Codex, Copilot CLI, Copilot in VS Code, OpenCode or Antigravity.
_Avoid_: Tool, provider

**Session**:
One conversation of a client. It keeps its messages and topics when it changes its name.
_Avoid_: Chat, instance

**Last contact**:
The last time that the bus heard from a session, through a hook, a tool call or its watcher. It does not say that the session is still open.
_Avoid_: Presence, heartbeat

**Online**:
Said of a session whose last contact is less than 15 minutes old.
_Avoid_: Active, open, connected

**Reachable**:
Said of a session whose last contact is less than 24 hours old: messages to a topic or to everyone are for it too.
_Avoid_: Active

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
Said of a session at rest, reachable and without a watcher, whose client can be started again to read a message.
_Avoid_: Available
