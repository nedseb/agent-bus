# Tasks

## 1. The facts on the server

- [x] 1.1 `SessionState.in_use` and `in_use` for each session of `/web/state`; verify with tests that fail without it
  that a session at work, watching, idle or unreported is in use, an offline one is not, and one whose client is open
  is in use while it is reachable and not once it is absent
- [x] 1.2 `background` in the answer of `/web/recipients`; verify with tests that fail without it that it is true when
  a session that can be woken would run in the background, false when only sessions that cannot be woken would, and
  false when nobody is reached, for a message being written and for a reminder; the test of `test_waking.py` that
  compares a whole answer gains `background`
- [x] 1.3 `waits_for` for each waiting request; verify with tests that fail without it the four values: a question to
  the user, a request to a group that one reply answers, a request that everyone of a topic must answer, and a request
  to one session; and that a request sent to one session or to the user with `everyone` is stored as `one`; the test
  of `test_conversations.py` that compares a whole waiting request gains `waits_for`

## 2. The page

- [ ] 2.1 `app.js` groups the sessions by `in_use`; `announced` reads `background`; `progress` and `stops` read
  `waits_for`, and keep their checks on `missing`; the rules they replace are removed; verify with
  `tests/web/logic.test.mjs`, whose data gain the new facts and whose expected texts do not change, and with a search:
  `isActive` is gone, `client_open` is no longer paired with `reachable`, and `progress` and `stops` no longer read
  `expects_reply`, nor `to` with `isGroup` or `USER`. What stays: the text of who will read a message
  (`logic.js:318`, from `state` and `reachable`), the choice of a recipient among reachable sessions (`app.js:574`), and
  `expects_reply` copied into the reading of a message and into the form

## 3. Checks

- [ ] 3.1 `GLOSSARY.md` gains **In use**: "Said of a session that is online, or whose client is open while it is
  reachable: the page lists it among the sessions in use, the others in the offline group. _Avoid_: Active, online";
  **Online** refers to it; the README does not change, since nothing visible does; `make ci` passes

## Workflow follow-up

- Archive the change as the last commit of the code pull request.
