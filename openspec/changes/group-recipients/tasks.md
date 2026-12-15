# Tasks

Each behavior starts with a test that fails without it. `make ci` is green at the end.

## 1. One rule

- [x] 1.1 The inbox, the watcher and wake-ups read the stored recipients of a message to every session; remove the reading by name in `_TAKEN`; verify the case of the issue, a session registered after the message, the sender, and a session that changes key
- [x] 1.2 Store the absent sessions of every message to a group, and count the missed messages to every session at the return; verify the line told to the session, a second absence that does not count the first one again, and that older messages are not counted
- [ ] 1.3 A request with no recipient is `nobody`, and a reply from outside does not change the count; it is not waiting, cannot be settled, and `bus_history` shows no count; verify `bus_history` and the page

## 2. Page

- [ ] 2.1 Absent sessions under the requests of agents to a group, and "Nobody received it"; verify in a browser, in French and English

## 3. End

- [ ] 3.1 README and `GLOSSARY.md`; archive the change as the last commit of the pull request
