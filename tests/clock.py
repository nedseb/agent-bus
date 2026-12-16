"""A clock for the tests: the base reads it, and the tests move it forward."""

from __future__ import annotations

import functools
import time
from collections.abc import Callable, Iterable

from agent_bus.db import AgentBusDB
from agent_bus.session_state import REACHABLE_SECONDS

STEP = REACHABLE_SECONDS / 2  # shorter than the delay past which a session is absent


class Clock:
    """Starts at the computer's time, which the hooks compare with the times of a conversation's file."""

    def __init__(self, start: float | None = None) -> None:
        self.now = time.time() if start is None else start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        if seconds < 0:
            raise ValueError("the clock only moves forward")
        self.now += seconds


def pass_time(clock: Clock, seconds: float, *signs: Callable[[], object]) -> None:
    """Move `clock` by `seconds`, in steps shorter than a day, calling each sign of life after each step.

    A session kept alive this way is never absent, so its contact notes no missed message.
    """
    end = clock.now + seconds
    while clock.now < end:
        clock.advance(min(STEP, end - clock.now))
        for sign in signs:
            sign()


def away(
    db: AgentBusDB, clock: Clock, *agents: str, hours: float = 25.0, signs: Iterable[Callable[[], object]] = ()
) -> None:
    """Let `hours` pass while the sessions not named stay, and the other `signs` of life are given all along.

    Every session that the base lists, but those named, gives a contact after each step: a session at work or known
    only by its window becomes a recent contact. A name that the base does not know is refused, since it would leave
    the session that the test meant alive.
    """
    with db.reading() as conn:
        known = {row["agent_id"] for row in conn.execute("SELECT agent_id FROM agents")}
    if unknown := sorted(set(agents) - known):
        raise ValueError(f"unknown sessions: {unknown}")
    staying = [a["agent_id"] for a in db.list_agents() if a["agent_id"] not in agents]
    pass_time(clock, hours * 3600, *(functools.partial(db.touch_agent, a) for a in staying), *signs)
