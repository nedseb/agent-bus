# Tasks

Each task starts with a test that fails without it.

## 1. The user on the bus

- [x] 1.1 Store messages from and to the user, warn an agent when no browser is signed in; verify a question to the user from unread to answered, and that the user receives nothing sent to a group
- [x] 1.2 Say on the four channels that a message of the user is not an approval, and adapt the Codex prompt
- [x] 1.3 Leave out a question of the user closed before it was read, in the inbox and in wake-ups

## 2. The routes of the page

- [x] 2.1 `/web/send` and `/web/close`; verify each effect, refusals without sign-in, with the token alone and from another origin
- [x] 2.2 Questions and messages to the user in the state, `reachable` and `wake` of sessions

## 3. The page

- [x] 3.1 Write to a session, a topic or everyone; verify in a browser
- [x] 3.2 Reply, stop waiting, questions to the user first, notifications; verify in a browser
- [x] 3.3 Both languages, both themes, 360 pixels and the keyboard; verify in a browser
- [ ] 3.4 README, description of the tools, `make ci`, review by another agent and archive
