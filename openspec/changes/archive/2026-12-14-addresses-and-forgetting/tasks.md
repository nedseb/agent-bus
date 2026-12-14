# Tasks

Each behavior starts with a test that fails without it. Each group is one pull request, usable without the next ones.

## 1. Before coding

- [x] 1.1 Try the hook of Claude Code in VS Code: right after a new conversation, `/clear`, a resumed conversation and in a
  subagent
- [x] 1.2 Try what becomes of the watcher after `/clear`, in a terminal: it goes on, so it must be stopped (done in 1.12.1)
- [x] 1.3 Try Copilot CLI after `/clear`: its environment variable gives the new conversation
- [x] 1.4 Try Antigravity in its editor: right in a new conversation, a subagent and a resumed conversation
- [x] 1.5 Measure the time that the hook adds to a call: 35 ms

## 2. Addresses (1.13.0 and 1.13.1: #98, #100)

- [x] 2.1 Automatic names become the only addresses; a chosen name still reaches its session for 24 hours
- [x] 2.2 The hook of Claude Code writes the conversation on each call, in a small separate program; install it, and verify
  `/clear`, and that its watcher still stops
- [x] 2.3 Refuse a call without a conversation, and an address shared by two sessions
- [x] 2.4 Remove chosen names, the fixed name, and the use of the process and of local files for identity;
  `agent-bus-watch` asks for `--agent-id`
- [x] 2.5 Titles in `bus_list_agents`; verify `share_titles`

## 3. Archiving and erasing (1.14.0: #102)

- [x] 3.1 Archive conversations: no delivery and no wake-up, except for what waits for the user
- [x] 3.2 A reply makes a conversation active, without delivering its old messages; `bus_history` gives a whole conversation
- [x] 3.3 Tell the sender once, without waking it, that a message was not read or that nobody replied
- [x] 3.4 Absent sessions: refuse a new conversation, accept a reply, keep the topics; verify a return after three days
- [x] 3.5 Erase conversations and forget sessions after 30 days; verify `history_days`, and a long conversation still active

## 4. Presence (1.15.0: #104)

- [x] 4.1 The tool server sends a sign of life every 30 seconds, named after the client process; it never delays a tool call, nor
  fails when the bus is stopped
- [x] 4.2 Link a process to its conversations through hooks and calls; verify `/clear` followed by
  nothing, two windows on one conversation, and a wake-up in the background beside an open window
- [x] 4.3 One state for the page, `bus_list_agents` and `agent-bus-status`: open, client open, offline; verify that the wake
  service still wakes a session interrupted during its work
- [x] 4.4 An open session is not absent after 24 hours
- [x] 4.5 Correct `GLOSSARY.md`, which avoids "open" and "presence"
- [x] 4.6 Leave to issue #36 the measurement of a whole day, possible once the sessions were started again

## 5. The page (1.16.0: #106)

- [x] 5.1 The title beside the client in a message, and a link to the box of the session; verify in a browser
- [x] 5.2 Sent and received in the tab of a session; verify in a browser, at 360 pixels too
- [x] 5.3 Archived conversations: less visible, hidden with one control
- [x] 5.5 Leave to issue #107 the choice of hiding them at first, after some days of use; they are shown until then
- [x] 5.4 "Not read" and "Send again"; what waits for the user stays first after a day; verify in a browser

## 6. End

- [x] 6.1 Correct `web-page-participation` and `GLOSSARY.md`
- [x] 6.2 README, `make ci`, and release notes that start with the end of chosen names. No `!` in the commits: the version
  stays 1.x
- [x] 6.4 Say at the start of the release notes of 1.14.0 that conversations are erased after 30 days, and how to keep them
- [x] 6.3 Review by two other agents, then archive
