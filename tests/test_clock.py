"""The clock of the bus: the base, the server and the page read the time through it."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from agent_bus.db import AgentBusDB
from agent_bus.topics import UnknownTopic
from tests.clock import Clock, away, pass_time
from tests.test_topics import TopicServerTestCase

HOUR = 3600.0
A, B = "claude@h:aaaaaaaa", "codex@h:bbbbbbbb"


class BaseClockTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.clock = Clock(1_000_000.0)
        self.db = AgentBusDB(Path(folder.name) / "bus.db", clock=self.clock)
        for name in (A, B):
            self.db.touch_agent(name, name.partition("@")[0], "h", "", {"session_id": name.rpartition(":")[2]})

    def names(self) -> list[str]:
        return sorted(agent["agent_id"] for agent in self.db.list_agents())

    def test_a_contact_takes_the_time_of_the_clock(self) -> None:
        self.clock.advance(5)
        self.db.touch_agent(A)
        self.assertEqual({a["agent_id"]: a["last_seen"] for a in self.db.list_agents()}[A], 1_000_005.0)

    def test_a_session_is_absent_once_the_clock_moves_a_day(self) -> None:
        self.clock.advance(25 * HOUR)
        self.db.touch_agent(A)
        self.assertEqual(self.names(), [A])
        self.db.send_message(A, "all", "hello")
        self.assertEqual(self.db.fetch_inbox(B), [])

    def test_away_keeps_every_other_session(self) -> None:
        away(self.db, self.clock, B)
        self.assertEqual(self.names(), [A])

    def test_away_refuses_a_session_that_the_base_does_not_know(self) -> None:
        with self.assertRaises(ValueError):
            away(self.db, self.clock, "codex@h:typo")

    def test_a_session_kept_alive_is_never_absent(self) -> None:
        pass_time(self.clock, 25 * HOUR, lambda: self.db.touch_agent(A), lambda: self.db.touch_agent(B))
        self.assertEqual(self.names(), [A, B])
        self.db.send_message(A, "all", "hello")
        self.assertEqual([m["body"] for m in self.db.fetch_inbox(B)], ["hello"])
        self.assertEqual(self.db.take_missed(B), {})


class ServerClockTest(TopicServerTestCase):
    """The server and the rules read the base's clock, which starts long ago: the computer's time is never right."""

    START = 1_000_000.0

    def test_watching_takes_the_time_of_the_clock(self) -> None:
        self.session(A, "aaaaaaaa")
        self.bus.watch_messages(A)
        watching = {a["agent_id"]: a for a in self.db.list_agents()}[A]["metadata"]["watching_at"]
        self.assertEqual(watching, self.START)

    def test_a_wake_daemon_is_forgotten_a_minute_after_it_asked(self) -> None:
        self.bus.fetch_wake_pending(hostname="h", client_type="claude")
        daemons = self.httpd.daemons
        self.assertTrue(daemons.alive("h", "claude", self.clock()))
        self.clock.advance(61)
        self.assertFalse(daemons.alive("h", "claude", self.clock()))

    def test_an_unknown_topic_lists_the_topics_of_the_clock(self) -> None:
        self.session(A, "aaaaaaaa", repo="wiki")
        self.clock.advance(31 * 24 * HOUR)
        self.session(B, "bbbbbbbb", repo="cours")
        with self.assertRaises(UnknownTopic) as raised:
            self.db.join_topic(B, "nope")
        self.assertEqual(raised.exception.topics, ["cours"])


class FakeClockTest(unittest.TestCase):
    def test_it_only_moves_forward(self) -> None:
        clock = Clock(10.0)
        clock.advance(2)
        self.assertEqual(clock(), 12.0)
        with self.assertRaises(ValueError):
            clock.advance(-1)

    def test_pass_time_gives_signs_in_steps_shorter_than_a_day(self) -> None:
        clock, seen = Clock(0.0), []
        pass_time(clock, 25 * HOUR, lambda: seen.append(clock()))
        self.assertEqual(clock(), 25 * HOUR)
        self.assertTrue(all(b - a < 24 * HOUR for a, b in zip([0.0, *seen], seen, strict=False)))


if __name__ == "__main__":
    unittest.main()
