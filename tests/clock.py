"""A clock for the tests: the base reads it, and the tests move it forward."""

from __future__ import annotations

import time
from collections.abc import Callable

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
