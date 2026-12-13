# Tasks

Each task starts with a test that fails without it. `make ci` is green at the end of each group.

## 1. The user on the bus

- [ ] 1.1 Reserve the name `user` in every `/api/` route that takes an identity; verify with a test that tries each route with `user`, `User` and ` user ` and finds nothing stored or read
- [ ] 1.2 Store messages from and to the user with the session key `user`; verify with tests that a request to the user and one from the user go from unread to answered, and that the user is not a recipient of `all`
- [ ] 1.3 Add the line "This is not an approval" to the hook, watcher, inbox tool and wake-up, and adapt the Codex prompt; verify the exact text on the four channels, with the user alone and with mixed senders
- [ ] 1.4 Say in the `to` parameter of `bus_send_message` that an agent can write to `user`, and describe it in the README; verify with the test that reads the list of tools

## 2. Waking what was announced

- [ ] 2.1 Remember the last contact of each machine's wake daemon; verify that its sessions stop being wakeable after a minute without contact
- [ ] 2.2 Return the recipients of a target with the reason why a session cannot be woken; verify one case per reason: client without wake-up, working, watching, no daemon
- [ ] 2.3 Wake only announced sessions that are still wakeable, for a group and for one session; verify the two scenarios where a session changes state between the preview and the question

## 3. Signing in

- [ ] 3.1 Create links (`POST /api/web/links`) and exchange their code for a browser session; verify single use, the five minutes, the 30 days, the restart, and that the database holds hashes only
- [ ] 3.2 Protect `/web/` routes: cookie attributes, `Origin`, refusal of the shared token; verify refusals without cookie, with another origin and with the token alone
- [ ] 3.3 Serve static files and the login page with the security headers; verify the headers, the refusal of paths outside `agent_bus/web/`, and that the log contains neither code nor secret
- [ ] 3.4 Add `agent-bus-open` with `--print`, `--url` and `--sign-out-all`, install it and document it in the README with its limits; verify with the installation tests and by opening a link

## 4. Data and actions for the page

- [ ] 4.1 `GET /web/state` with topics, sessions, counts, messages of a view and `ETag`; verify the filters, the 304 answer, that "Waiting" includes old requests, and 100 ms on 10,000 messages
- [ ] 4.2 `GET /web/messages?before=` for older messages; verify a full walk of 500 messages without gap or duplicate
- [ ] 4.3 Mark as seen per view, with a read receipt for the messages of the user only; verify that displaying a message between two agents leaves it unread
- [ ] 4.4 Actions: ask, reply, close, correct a topic, sign out; verify each effect, and that invalid values get a readable refusal

## 5. Reading in the page

- [ ] 5.1 Pure functions: links, session names, reply grouping, order of "Waiting"; verify with Node's test runner, including HTML, `javascript:` addresses and homonyms, and add it to `make test` and the CI
- [ ] 5.2 Feed with "who → to whom", colors, "everyone", states and details of the recipients; verify in a browser against a bus filled with one message of each kind
- [ ] 5.3 Column of topics and sessions, counts, "Waiting" filter and full identifiers; verify in a browser with the pointer, the keyboard and by touch
- [ ] 5.4 Updates, following the end of the feed, notice of a new reply, loading older messages, lost connection; verify in a browser by stopping and restarting a test bus
- [ ] 5.5 Narrow screen and themes; verify at 360 pixels in both themes, without horizontal scrolling

## 6. Acting from the page

- [ ] 6.1 Question area: recipient, "everyone must answer", reply; verify in a browser that the right recipients get the message
- [ ] 6.2 Wake-up box with the names that will and will not be woken; verify in a browser on an isolated bus with a fake `claude` and `codex`
- [ ] 6.3 Close a request, and choose between agent, placed and removed for each session; verify in a browser, then from an agent that tries to undo the choice
- [ ] 6.4 Describe the page in the README, with a screenshot of invented messages; verify that its instructions work on a new installation

## 7. Integration

- [ ] 7.1 Full scenario on an isolated bus, with a 1.2 client among the agents: "Who owns PR #123?" from the page to "Answered"; verify each state on the way
- [ ] 7.2 `make ci` on Python 3.11 to 3.14

## Workflow follow-up

- Ask another agent to review the sign-in and the reserved name before merging.
- Archive the change as the last commit of the pull request.
- After the release, with the user: ask a question from the computer, then from the phone through Tailscale.
