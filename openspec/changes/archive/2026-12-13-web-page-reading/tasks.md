# Tasks

Each task starts with a test that fails without it. `make ci` is green at the end of each group.

## 1. The name of the user

- [x] 1.1 Reserve the name `user` in every `/api/` route that takes an identity; verify with a test that tries each route with `user`, `User` and ` user ` and finds nothing stored or read
- [x] 1.2 Refuse messages sent to `user`; verify that the agent is told to ask in its own window

## 2. Signing in

- [x] 2.1 Create links (`POST /api/web/links`) and exchange their code for a browser session; verify single use, the five minutes, the 30 days, the restart, and that the database holds hashes only
- [x] 2.2 Protect `/web/` routes: cookie attributes, `Origin`, refusal of the shared token; verify refusals without cookie, with another origin and with the token alone
- [x] 2.3 Serve static files and the login page with the security headers; verify the headers, the refusal of paths outside `agent_bus/web/`, and that the log contains neither code nor secret
- [x] 2.4 Add `agent-bus-open` with `--print`, `--url` and `--sign-out-all`, and install it; verify with the installation tests and by opening a link
- [x] 2.5 Sign the current browser out; verify that its next request is refused and that another browser stays signed in

## 3. Data for the page

- [x] 3.1 `GET /web/state` with topics, every session with its topics, counts, messages of a view and `ETag`; verify the filters, a session without topic, the 304 answer, and 100 ms on 10,000 messages
- [x] 3.2 Waiting requests, whatever their age, with their last activity and the window to open; verify the order, the limit of 24 hours, and that a late reply brings a request back
- [x] 3.3 `GET /web/messages?before=` for older messages; verify a full walk of 500 messages without gap or duplicate
- [x] 3.4 `POST /web/seen`; verify that a message is seen in every view and browser, that older messages are seen at the first sign-in, and that a message between two agents stays unread

## 4. Reading in the page

- [x] 4.1 Pure functions: links, session names, reply grouping, order of "Waiting", what to notify; verify with Node's test runner, including HTML, `javascript:` addresses and homonyms, and add it to `make test` and the CI
- [x] 4.2 Texts in French and English; verify that both have the same keys, the choice of language, and that every error code of the server has a text
- [x] 4.3 Feed with "who → to whom", colors, "everyone", states, details of the recipients and folded messages; verify in a browser against a bus filled with one message of each kind
- [x] 4.4 Column of topics and sessions, counts, "Waiting" filter with its "Older" group, full identifiers and window to open; verify in a browser with the pointer, the keyboard and by touch
- [x] 4.5 Updates, following the end of the feed, notice of a new reply, loading older messages, lost connection; verify in a browser by stopping and restarting a test bus
- [x] 4.6 Title count and notifications; verify in a browser with the tab hidden, visible and opened again, and with the permission refused
- [x] 4.7 Narrow screen and themes; verify in the responsive mode of a browser at 360 pixels, in both themes, without horizontal scrolling

## 5. Integration

- [x] 5.1 Full scenario on an isolated bus, with a 1.2 client among the agents: a request goes from "Not read yet" to "Waiting", to an awaited approval, then to "Answered"; verify each state in the page
- [x] 5.2 Describe the page, its sign-in and its limits in the README, with a screenshot of invented messages; verify that the instructions work on a new installation
- [x] 5.3 `make ci` on Python 3.11 to 3.14

## Workflow follow-up

- Ask another agent to review the sign-in and the reserved name before merging.
- Archive the change as the last commit of the pull request.
- A trial on a real phone through Tailscale is welcome, but does not hold the release.
