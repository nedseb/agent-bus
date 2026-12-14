# Tasks

Each behavior starts with a test that fails without it. Each group is one pull request, usable without the next ones.

## 1. Before coding

- [ ] 1.1 Try the hook of Claude Code in VS Code: new conversation, `/clear`, resumed conversation, subagent
- [ ] 1.2 Try what becomes of the watcher after `/clear`, and correct the design if needed
- [ ] 1.3 Measure the time that the hook adds to a call

## 2. Addresses

- [ ] 2.1 One rule for the six clients; verify that old addresses still reach their session
- [ ] 2.2 The hook of Claude Code writes the conversation on each call; install it, and verify `/clear`
- [ ] 2.3 Refuse a call without a conversation, and an address shared by two sessions
- [ ] 2.4 Remove chosen names, the fixed name, the search by process and the local files
- [ ] 2.5 Titles in `bus_list_agents`; verify `share_titles`

## 3. Forgetting

- [ ] 3.1 Expire unread messages and requests after 24 hours; tell both sides once, without waking them
- [ ] 3.2 Keep what waits for the user
- [ ] 3.3 Forget silent sessions; verify one that comes back
- [ ] 3.4 Erase conversations after 30 days; verify `history_days`, and a long conversation that is still active

## 4. The page

- [ ] 4.1 The title beside the client in a message, and a link to the box of the session; verify in a browser
- [ ] 4.2 Sent and received in the tab of a session; verify in a browser, at 360 pixels too
- [ ] 4.3 "Expired unread" and "Send again"; verify in a browser

## 5. End

- [ ] 5.1 Correct `web-page-participation` and `GLOSSARY.md`
- [ ] 5.2 README, release notes that announce the erasing and the end of chosen names, `make ci`
- [ ] 5.3 Review by two other agents, then archive
