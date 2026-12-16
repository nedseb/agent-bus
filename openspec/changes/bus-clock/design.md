# Design

## Context

- The modules of the bus's rules (`lifetime`, `presence`, `topics`, `waking`, `conversations`, `feed`) take `now` as a
  parameter. The base calls them with `time.time()`, read in each of its methods: 29 readings in `db.py`.
- `web.py` reads `time.time()` 9 times: links and signed-in browsers (`SIGNED_IN_SECONDS`, 30 days), the guard against
  double reminders, waking, the page's state, closing a conversation. `server.py` reads it twice: `watching_at` and
  the wake daemons heard.
- Two functions of the rules still read the time themselves: `topics.require_topic`, to list the topics in its error
  (called by `join`, `leave`, `message_topic`, `db.py`, `waking.py` and `web.py`), and `feed.state`, which a test of
  `test_lifetime.py` also calls.
- `waking.Daemons` keeps in memory when each wake daemon was last heard; one silent for `DAEMON_SECONDS` (60 s) is not
  counted. The tests mark daemons as heard with `time.time()`.
- Every server of the tests runs in the tests' own process: `AgentBusHTTPServer(..., db=...)`. The programs that the
  tests start apart (watcher, tool server, hooks) talk to that server, which owns the base.
- `test_lifetime.py` patches `time.time` for the whole process with `self.now`, which `test_presence.py` inherits:
  its `wait(seconds, *alive)` moves time in steps of `presence.SIGN_SECONDS` while processes give signs of life.
- `db.touch_agent(agent_id)` records a contact without changing the fields it is not given. Before that, it notes the
  messages that a session absent for more than `REACHABLE_SECONDS` (24 hours) missed, and with a folder it joins the
  folder's topic again.
- The hook of Claude Code computes how long ago the user wrote from the computer's time and the times of the
  conversation's file (`user_waits.py`).
- No SQL of the bus uses SQLite's own time functions.

## Goals / Non-Goals

**Goals:** one clock per bus server, given to the base; tests that age the bus through the base's interface, without
knowing its tables; no change for a running bus.

**Non-Goals:** a clock for the programs beside the agents; scheduling (timers, sleeps, `time.monotonic`); the raw SQL
of the tests that does not change a date.

## Decisions

### 1. The clock is a function given to the base

`AgentBusDB(db_path, clock=time.time)`, with `clock: Callable[[], float]`, kept as the attribute `clock`. Each method
calls `self.clock()` where it called `time.time()`. There is no clock class in the bus's code.

*Alternative: a `Clock` class with `now()` in the bus.* One real adapter only: a type would add an interface and no
behaviour.

### 2. The server, the page and the rules read the base's clock

`server.py` and `web.py` call `self.db.clock()`. `require_topic(conn, name, now)` and `feed.state(..., now)` receive
the time from their callers. A test then has only one clock to move, whatever path it uses.

### 3. A fake clock that only moves forward

`tests/clock.py` holds `Clock`. It starts at the computer's time when it is created, because the hook compares the
computer's time with the times of a conversation's file; calling it returns its time; `advance(seconds)` moves it
forward. It stands still between two calls to `advance`: where the order of two steps matters and both would get the
same time, the test advances it by one second.

Every time that a test hands to the bus (`watching_at`, `since_ts`, a daemon heard, a row inserted in SQL) comes from
the base's clock, never from `time.time()`. A base reopened on the same file gets the same clock. `LifetimeTest`
replaces its patch of `time.time` with a `Clock`, and `self.now` reads it, so that `test_presence.py` keeps its
helpers.

### 4. Aging the bus: moving the clock with signs of life

Moving the clock ages everything at once. Whatever must stay alive gives its own sign of life:

| What stays alive | Its sign of life |
| --- | --- |
| A session | `db.touch_agent(agent_id)`, or the hook or the tool when that is what the test checks |
| A client process (an open window) | `db.sign_of_life(process)` |
| A wake daemon | `daemons.heard(host, client, db.clock())` |
| The browser signed in to the page | signing in again, past 30 days |

A shared helper in `tests/clock.py` moves the clock by more than a day in steps shorter than `REACHABLE_SECONDS`, and
calls the signs of life it is given after each step, as `wait` of `test_presence.py` does; a session that stays is
therefore never absent, and its contact notes no missed message. What must look old (a message, a wait, a session that
leaves) is created before the clock moves; what must look recent, after.

*Alternative: keep helpers that move dates, written over the clock.* They would still need to know which tables hold
dates.

### 5. What stays in SQL

- `test_the_oldest_approval_of_a_conversation_comes_first` (`test_conversations.py`): it needs a message older than
  the message created before it, to show that approvals are sorted by time and not by number. A clock that only moves
  forward cannot give that; the test keeps its update of `created_at`, with a comment that says why.
- The changes that are not dates: host names, metadata, recipients, the task, the conversation of a message, the base
  of VS Code. They do not depend on time; another change may take them up.

No test of a base of an older version moves a date today.

## Risks / Trade-offs

- [A test changes what it checks while it is rewritten] → Each rewritten test keeps its assertions; only the steps
  that age the bus change, and the pull request lists the tests whose order of steps changed.
- [A test depended on real time passing, now frozen] → It fails, and moves the clock where time must pass.
- [Moving the clock ages what the SQL updates left alone: process signs, daemons, the page's sign-in, `watching_at`,
  what `erase` removes] → Decision 4 lists every sign of life; a test that relied on something staying young without
  saying so fails, and gives that sign.
- [A test that patched `time.time` everywhere also changed the time seen by the hooks] → Only the hook of Claude Code
  reads the computer's time, against the times of a file that the test writes with the computer's time; `Clock`
  starts at the computer's time for that reason.
- [A running bus behaves differently] → The default clock is `time.time`, read at the same places.
