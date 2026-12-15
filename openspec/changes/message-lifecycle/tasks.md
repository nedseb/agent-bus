# Tasks

## 1. The module and its reading

- [x] 1.1 Count the queries of an inbox and of the page on a copy of a real base, with a script outside the repository,
  and keep the numbers for the pull request
- [x] 1.2 `lifetime.Reading` gives `status`, `waits`, `active` and `delivered`; `requests.py` moves into
  `lifetime.py`, and the modules that imported it import `lifetime`; verify with a test that fails without it that a
  reading computes the state of a request once, and that `delivered` agrees with the SQL for a conversation active,
  archived, and opened again by a reply; the tests of the bus pass unchanged
- [x] 1.3 `conversations.py`, `feed.py`, `db.py` and `web.py` use one reading per operation, and no longer import
  `message_status` or `is_waiting`; verify with `grep` and the tests of the bus

## 2. SQL and transitions inside the module

- [x] 2.1 The inbox, the missed messages and the wake-ups are functions of `lifetime.py`; `_TAKEN` and `DELIVERED` leave
  `db.py`, and `_FOR_SESSION` and `_ADDRESSED` move to `topics.py`, used by `lifetime.py` and the history; verify with
  `grep` and the tests of the bus
- [x] 2.2 Settling, closing a request, closing a conversation, filing a message, giving a day to an answer of the user,
  and erasing are functions of `lifetime.py`; verify with the tests of the bus

## 3. Facts for the page

- [x] 3.1 Each message of the page has `settleable` and each recipient `reading`, and neither is in `status`; verify
  with tests that take the cases of `canSettle` and `readingKey` and fail without them, and that `bus_history` does
  not show them
- [ ] 3.2 `web/logic.js` drops `canSettle` and `readingKey`, and `web/app.js` reads the facts; verify
  `make test-page`, and the page in a browser, in French and English, at 1400 and 360 pixels

## 4. Checks

- [ ] 4.1 Count the queries again on the same copy: no more than in 1.1
- [ ] 4.2 `GLOSSARY.md` names the states of a request; the design of `web-page-participation` names `lifetime.py`
  instead of `requests.py`; the README does not change, since nothing visible does; `make ci` passes

## Workflow follow-up

- Archive the change as the last commit of the pull request.
