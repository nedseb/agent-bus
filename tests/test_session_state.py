"""What the bus knows of a session at a given time. The clock is a parameter: nothing waits nor changes the past."""

import json
import unittest
from dataclasses import replace
from typing import Any

from agent_bus.format import state_text
from agent_bus.session_state import ONLINE_SECONDS, SessionState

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


class InUseTest(unittest.TestCase):
    """The page lists the sessions in use, the others in its offline group."""

    def test_in_use(self) -> None:
        cases = [
            (state("busy"), True),
            (state("idle", watched=1), True),
            (state("idle"), True),
            (state("active"), True),
            (state("idle", silent=16 * MINUTE), False),
            (replace(state("idle"), presence="closed"), False),
            (replace(state("idle", silent=2 * HOUR), presence="client"), True),
            (replace(state("idle", silent=25 * HOUR), presence="client"), False),
        ]
        for found, expected in cases:
            with self.subTest(activity=found.activity, reachable=found.reachable):
                self.assertEqual(found.in_use, expected)


class ActivityTest(unittest.TestCase):
    def test_activity(self) -> None:
        cases = [
            (state("busy"), "working"),
            (state("idle"), "idle"),
            (state("active"), "unreported"),
            (state("reviewing"), "unreported"),
            (state("active", watched=1), "watching"),
            (state("idle", watched=1), "watching"),
            (state("busy", watched=1), "working"),
            (state("busy", silent=16 * MINUTE), "offline"),
            (state("idle", silent=16 * MINUTE), "offline"),
            (state("active", silent=16 * MINUTE), "offline"),
            (replace(state("idle", silent=HOUR), presence="open"), "idle"),
            (replace(state("active", silent=HOUR), presence="open"), "unreported"),
            (replace(state("busy", silent=HOUR), presence="open"), "unreported"),
            (replace(state("idle", silent=HOUR), presence="client"), "client_open"),
            (replace(state("idle"), presence="client"), "idle"),
            (replace(state("busy", watched=1), presence="closed"), "offline"),
        ]
        for found, expected in cases:
            with self.subTest(found):
                self.assertEqual(found.activity, expected)


class SeveralNamesTest(unittest.TestCase):
    def of(self, *names: tuple[str, float]) -> SessionState:
        rows = [
            {"client_type": "claude", "status": s, "last_seen": NOW - silent, "metadata": "{}"} for s, silent in names
        ]
        return SessionState.of_names(rows, NOW)

    def test_the_current_name_says_what_the_session_does(self) -> None:
        self.assertEqual(self.of(("busy", 60), ("idle", 10)).activity, "idle")
        self.assertEqual(self.of(("idle", 60), ("busy", 10)).activity, "working")
        self.assertEqual(self.of(("busy", 60), ("idle", 10)).wake, "group")

    def test_a_contact_under_any_name_counts(self) -> None:
        found = self.of(("active", 10), ("idle", 20 * MINUTE))
        self.assertEqual((found.silent, found.activity), (10, "idle"))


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

    def test_a_session_interrupted_during_its_turn(self) -> None:
        self.assertEqual(state("busy", silent=15 * MINUTE).wake, "")
        self.assertEqual(state("busy", silent=15 * MINUTE + 1).wake, "group")
        self.assertEqual(state("busy", silent=15 * MINUTE + 1, client="copilot-vscode").wake, "")
        self.assertEqual(state("busy", silent=25 * HOUR).wake, "")

    def due(self, found: SessionState) -> bool:
        return found.wake_due(grace_seconds=5, busy_ttl_seconds=ONLINE_SECONDS, max_idle_age_seconds=24 * HOUR)

    def test_the_wake_daemon_waits_for_the_end_of_the_turn(self) -> None:
        self.assertFalse(self.due(state(silent=4)))
        self.assertTrue(self.due(state(silent=5)))

    def test_a_session_silent_for_too_long_is_no_longer_at_work(self) -> None:
        self.assertFalse(self.due(state("busy", silent=15 * MINUTE - 1)))
        self.assertTrue(self.due(state("busy", silent=15 * MINUTE)))

    def test_the_wake_daemon_leaves_the_others_alone(self) -> None:
        for found in (state("active", silent=HOUR), state(silent=25 * HOUR), state(silent=60, watched=1)):
            with self.subTest(found):
                self.assertFalse(self.due(found))


class TextTest(unittest.TestCase):
    def test_agents_read_the_words_of_the_page(self) -> None:
        known = {"online": True, "status": "idle", "watching": False}
        cases = [
            ({**known, "status": "busy", "state": "working"}, "at work"),
            ({**known, "state": "idle"}, "at rest"),
            ({**known, "status": "active", "state": "unreported"}, "state unknown"),
            ({**known, "status": "reviewing", "state": "unreported"}, "state unknown, reviewing"),
            ({**known, "online": False, "state": "offline"}, "offline"),
            ({**known, "online": False, "state": "client_open"}, "client open"),
            # bus-watch.md: an agent looks for this word before it starts its watcher
            ({**known, "watching": True, "state": "watching"}, "at rest, watching"),
            ({**known, "status": "busy", "watching": True, "state": "working"}, "at work, watching"),
            ({**known, "status": "active", "watching": True, "state": "watching"}, "watching"),
        ]
        for agent, expected in cases:
            with self.subTest(expected):
                self.assertEqual(state_text(agent), expected)

    def test_a_server_that_does_not_give_the_state(self) -> None:
        self.assertEqual(state_text({"online": True, "status": "busy", "watching": True}), "online, busy, watching")
        self.assertEqual(state_text({"online": False, "status": "idle"}), "offline, idle")


if __name__ == "__main__":
    unittest.main()
