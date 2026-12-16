# Tasks

## 1. The clock

- [x] 1.1 `tests/clock.py` with `Clock` (`__call__`, `advance`); `AgentBusDB` takes `clock=time.time` and calls it
  wherever it read `time.time()`; verify with tests that fail without it that a session recorded by the base has the
  clock's time as its last contact, and is absent, no longer receiving a message sent to `all`, once the clock moves
  25 hours, with no SQL
- [x] 1.2 `server.py` and `web.py` read the base's clock; `require_topic` and `feed.state` receive `now` from their
  callers; verify with tests that fail without it that a link to the page expires and a signed-in browser is signed
  out when the base's clock moves, that `watching_at` takes the base's clock after a watch request, that a wake daemon
  heard by the server is no longer counted once the clock moves 61 seconds, and that the error for an unknown topic
  lists the topics read at the base's clock
- [x] 1.3 The helper that moves the clock by more than a day in steps shorter than `REACHABLE_SECONDS`, with the signs
  of life it is given; verify with a test that fails without it that a session kept alive through 25 hours is never
  absent and notes no missed message

## 2. The tests

- [ ] 2.1 `LifetimeTest` uses a `Clock` in place of its patch of `time.time`, `self.now` reads it, and `test_presence.py`
  keeps its helpers; the helpers that age the bus go: `age` of `test_lifetime.py`, `test_identity.py`,
  `test_user_waits.py` and `test_conversations.py`, and `absent`, `away` and `miss_two_messages` of `test_topics.py`;
  keep every assertion
- [ ] 2.2 The other raw SQL updates of a date and the patches of `time.time` go from `test_agent_bus.py`,
  `test_conversations.py`, `test_identity.py`, `test_lifetime.py`, `test_presence.py`, `test_topics.py`,
  `test_user_questions.py`, `test_user_waits.py`, `test_user_writes.py`, `test_waking.py` and `test_web.py`; every
  time that a test hands to the bus comes from the base's clock, `test_reminders.py` included; keep every assertion,
  except `test_the_oldest_approval_of_a_conversation_comes_first`, which keeps its SQL with a comment
- [ ] 2.3 Verify that nothing else is left:
  `grep -nE "UPDATE \w+ SET .*(last_seen|created_at|last_at|signed_at|expires_at)" tests` gives only the test kept,
  `grep -nE "mock.patch\(.*time\.time" tests` gives nothing, and `grep -n "time.time()" tests` gives no time handed to
  the bus

## 3. Checks

- [ ] 3.1 `GLOSSARY.md` names the clock of the bus; the README does not change, since nothing visible does; `make ci`
  passes, and the pull request lists the tests whose order of steps changed

## Workflow follow-up

- Archive the change as the last commit of the code pull request.
