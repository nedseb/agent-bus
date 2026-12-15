# Proposal

Issue [#118](https://github.com/nedseb/agent-bus/issues/118), found by the architecture review of 2026-12-15. Out of
scope: anything that agents or users can see, who receives a message to a group (settled by `group-recipients`), the
reports of `bus_waiting_for_user`, and the speed of the bus.

## Why

The life of a message is decided in many places. `requests.py` computes the state of a request, and `lifetime.py`,
`conversations.py` and `db.py` filter it again. "Delivered" is written once in SQL and once in Python. The rules of the
questions of the user are written where they are used, and the page computes again whether a question can be settled
and what a recipient did. The rule "a question of the user waits until they settle it" touched 7 files; the second
delivery of `web-page-participation` will touch the same ones.

## What Changes

- One module owns the states of a message and of a request, and their transitions: unread, read, waiting, waiting for
  the user, answered, settled or closed, nobody; delivered, archived, erased.
- The other modules ask it for states and facts. Its SQL fragments and its rules of the questions of the user stay
  inside it.
- The page receives two facts already computed: whether the user can settle a question, and what each recipient did
  with a message. It no longer computes them.
- Nothing that agents or users see changes. The tests of the bus stay as they are.
- No reading of the inbox or of the page makes more queries than today. Measured on a copy of a real base (13
  sessions, 305 messages, 81 open requests): 10 to 12 queries for an inbox, 119 for the page.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

None: no requirement changes, so the change declares `skip_specs`.

## Impact

- **Code**: `lifetime.py` takes in `requests.py`, which goes. `conversations.py`, `feed.py`, `db.py` and `web.py` call
  it; `web/logic.js` loses `canSettle` and `readingKey`.
- **Page data**: each message gains `settleable`, and each of its recipients `reading`. The page and the server are
  installed together.
- **Database, tools, hooks**: unchanged.
