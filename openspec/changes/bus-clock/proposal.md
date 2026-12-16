# Proposal

Issue [#130](https://github.com/nedseb/agent-bus/issues/130), found by the architecture review of 2026-12-15 (fourth
track). Out of scope: the programs that run beside the agents (hooks, watcher, wake daemon, tool server, display of
times), and the raw SQL of the tests that does not change a date.

## Why

The rules of the bus already receive the time as a parameter, but the base reads it itself, 29 times, and so do the
web page (9 times) and the HTTP server (2 times). To make a session look away or a message look old, the tests move
dates in the tables: 37 raw SQL updates in 11 test files, seven of them inside helpers, plus 6 patches of `time.time`.
These tests depend on the schema, not on the interface, and a new date column breaks them silently.

## What Changes

- The base receives a clock when it is created: a function that returns the time in seconds, `time.time` when none is
  given. Every reading of the time by the base goes through it.
- The HTTP server and the web page read the time through the base's clock, as do the two functions of the bus's
  modules that still read it themselves (`topics.require_topic`, `feed.state`), which receive it as a parameter.
- The tests get a fake clock that only moves forward. To age the bus, a test moves it, while the things that must stay
  alive give their sign of life: sessions, client processes, wake daemons, the browser signed in to the page.
- The helpers that age the bus, the raw SQL updates of a date and the patches of `time.time` go from the tests, with
  one exception: the test that needs a message older than the message created before it.
- Nothing changes for agents, for the user or for a running bus: the default clock is the computer's.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

None: no requirement changes, so the change declares `skip_specs`.

## Impact

- **Code**: `db.py`, `server.py`, `web.py`, `topics.py`, `feed.py` and the callers of `require_topic` (`waking.py`).
  `AgentBusDB(path)` keeps working.
- **Tests**: a new helper `tests/clock.py`; the tests that age the bus are rewritten without changing what they check,
  in `test_agent_bus.py`, `test_conversations.py`, `test_identity.py`, `test_lifetime.py`, `test_presence.py`,
  `test_topics.py`, `test_user_questions.py`, `test_user_waits.py`, `test_user_writes.py`, `test_waking.py`,
  `test_web.py`, and `test_reminders.py` for the daemons it marks as heard.
- **Database, hooks, page, watcher, wake daemon, tool server**: unchanged.
