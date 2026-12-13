"""What the bus knows of a session at a given time. The clock is a parameter: nothing waits nor changes the past."""

import json
import unittest
from typing import Any

from agent_bus.session_state import SessionState

NOW = 1_800_000_000.0
MINUTE, HOUR = 60.0, 3600.0


def state(
    status: str = "idle", silent: float = 0.0, watched: float | None = None, client: str = "claude"
) -> SessionState:
    """Return the state, at NOW, of a session silent for some seconds, whose watcher polled `watched` seconds ago."""
    metadata: dict[str, Any] = {} if watched is None else {"watching_at": NOW - watched}
    row = {"client_type": client, "status": status, "last_seen": NOW - silent, "metadata": json.dumps(metadata)}
    return SessionState.of(row, NOW)


class LastContactTest(unittest.TestCase):
    def test_online_for_fifteen_minutes(self) -> None:
        self.assertTrue(state(silent=15 * MINUTE).online)
        self.assertFalse(state(silent=15 * MINUTE + 1).online)

    def test_reachable_for_a_day(self) -> None:
        self.assertTrue(state(silent=24 * HOUR).reachable)
        self.assertFalse(state(silent=24 * HOUR + 1).reachable)

    def test_watching_for_fifteen_seconds(self) -> None:
        self.assertTrue(state(watched=15).watching)
        self.assertFalse(state(watched=16).watching)
        self.assertFalse(state().watching)

    def test_unreadable_metadata_says_nothing(self) -> None:
        for raw in ("", "{", "[]", '{"watching_at": "now"}'):
            with self.subTest(raw):
                row = {"client_type": "claude", "status": "idle", "last_seen": NOW, "metadata": raw}
                self.assertFalse(SessionState.of(row, NOW).watching)


class ActivityTest(unittest.TestCase):
    def test_activity(self) -> None:
        cases = [
            (state("busy"), "working"),
            (state("idle"), "idle"),
            (state("active"), "idle"),
            (state("idle", watched=1), "watching"),
            (state("busy", watched=1), "working"),
            (state("busy", silent=16 * MINUTE), "offline"),
            (state("idle", silent=16 * MINUTE), "offline"),
        ]
        for found, expected in cases:
            with self.subTest(found):
                self.assertEqual(found.activity, expected)


class WakeTest(unittest.TestCase):
    def test_which_messages_can_wake_a_session(self) -> None:
        self.assertEqual(
            {c: state(client=c).wake for c in ("claude", "codex", "copilot-cli", "copilot-vscode")},
            {"claude": "group", "codex": "group", "copilot-cli": "group", "copilot-vscode": "direct"},
        )
        for found in (
            state(client="antigravity"),
            state("busy"),
            state("active"),
            state(watched=1),
            state(silent=25 * HOUR),
        ):
            with self.subTest(found):
                self.assertEqual(found.wake, "")

    def due(self, found: SessionState) -> bool:
        return found.wake_due(grace_seconds=5, busy_ttl_seconds=600, max_idle_age_seconds=24 * HOUR)

    def test_the_wake_daemon_waits_for_the_end_of_the_turn(self) -> None:
        self.assertFalse(self.due(state(silent=4)))
        self.assertTrue(self.due(state(silent=5)))

    def test_a_session_silent_for_too_long_is_no_longer_at_work(self) -> None:
        self.assertFalse(self.due(state("busy", silent=599)))
        self.assertTrue(self.due(state("busy", silent=600)))

    def test_the_wake_daemon_leaves_the_others_alone(self) -> None:
        for found in (state("active", silent=HOUR), state(silent=25 * HOUR), state(silent=60, watched=1)):
            with self.subTest(found):
                self.assertFalse(self.due(found))


if __name__ == "__main__":
    unittest.main()
