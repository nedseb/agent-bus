"""A name that another session takes after a long absence: each keeps what is its own."""

from __future__ import annotations

import json
import time
import unittest
from typing import Any

from test_identity import PROCESS, A, B, IdentityTestCase

from agent_bus.identity import session_agent_id

SENDER = "someone@x"


class TakenNameTestCase(IdentityTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.db.register_agent(SENDER, "claude", "x")

    def away(self, *names: str) -> None:
        with self.db.transaction() as conn:
            for name in names:
                conn.execute("UPDATE agents SET last_seen = ? WHERE agent_id = ?", (time.time() - 25 * 3600, name))

    def bodies(self, name: str) -> list[str]:
        return [m["body"] for m in self.db.fetch_inbox(name)]

    def topics(self, name: str) -> list[str]:
        return next(a["topics"] for a in self.db.list_agents() if a["agent_id"] == name)

    def identified(self, name: str, session: str, **more: Any) -> None:
        self.db.touch_agent(name, "claude", "h", metadata_update={"session_id": session}, **more)


class WaitingMessageTest(TakenNameTestCase):
    def test_it_stays_with_the_session_that_had_the_name(self) -> None:
        for kind in ("identified", "unidentified"):
            with self.subTest(kind=kind):
                old, still, new = (f"{kind}-{n}" for n in ("old", "still", "new"))
                for name, session in ((old, A), (new, B)):
                    if kind == "identified":
                        self.identified(name, session)
                    else:
                        self.db.touch_agent(name)
                self.db.send_message(SENDER, old, "for the first")
                self.db.register_agent(still, previous_id=old)
                self.away(old)
                self.db.register_agent(old, previous_id=new)
                self.db.send_message(SENDER, old, "for the second")
                self.assertEqual(self.bodies(old), ["for the second"])
                self.assertEqual(self.bodies(still), ["for the first"])

    def test_it_does_not_wake_the_new_owner(self) -> None:
        self.identified("old", A, status="idle")
        self.db.send_message(SENDER, "old", "wake up", wake=True)
        self.db.register_agent("still", "claude", "h", status="idle", previous_id="old")
        self.away("old")
        self.identified("new", B)
        self.db.register_agent("old", "claude", "h", status="idle", previous_id="new")
        woken = {p["agent"]["agent_id"] for p in self.db.fetch_wake_pending("h", grace_seconds=0.0)}
        self.assertEqual(woken, {"still"})

    def test_the_history_of_the_name_is_not_the_one_of_its_new_owner(self) -> None:
        self.identified("old", A)
        self.db.send_message(SENDER, "old", "received by the first")
        self.db.send_message("old", SENDER, "sent by the first")
        self.away("old")
        self.identified("new", B)
        self.db.register_agent("old", previous_id="new")
        self.db.send_message("old", SENDER, "sent by the second")
        self.assertEqual([m["body"] for m in self.db.list_messages("old")], ["sent by the second"])

    def test_a_message_sent_before_the_first_contact_is_delivered(self) -> None:
        self.db.send_message(SENDER, "new", "welcome")
        self.identified("before", A)
        self.db.register_agent("new", previous_id="before")
        self.assertEqual(self.bodies("new"), ["welcome"])

    def test_it_follows_a_fixed_name_from_one_conversation_to_the_next(self) -> None:
        self.identified("fixed", A, repo="x")
        self.identified("fixed", B, repo="x")
        self.identified("fixed", A)
        self.db.send_message(SENDER, "fixed", "for this window")
        self.identified("fixed", B)  # it already has topics of its own
        self.assertEqual(self.bodies("fixed"), ["for this window"])


class UnidentifiedOwnerTest(TakenNameTestCase):
    """Without an identifier, the name was the key of the session."""

    def take(self) -> None:
        self.db.touch_agent("old", repo="first")
        self.db.join_topic("old", "shared", create=True)
        self.db.send_message(SENDER, "#shared", "announcement")
        self.db.send_message(SENDER, "old", "direct")
        self.db.set_user_wait("old", "May I?")
        self.db.record_wake_note("old", [], time.time())
        self.away("old")
        self.db.touch_agent("new", repo="second")
        self.db.register_agent("old", repo="second", previous_id="new")

    def test_the_new_owner_inherits_nothing(self) -> None:
        self.take()
        self.assertEqual(self.topics("old"), ["second"])
        self.assertEqual(self.bodies("old"), [])
        self.assertEqual(self.db.fetch_wake_notes("old"), [])
        self.assertFalse(next(a for a in self.db.list_agents() if a["agent_id"] == "old")["waits_for_user"])

    def test_the_new_owner_keeps_what_it_had(self) -> None:
        self.db.touch_agent("new", repo="second")
        self.db.send_message(SENDER, "new", "mine")
        self.take()
        self.assertEqual(self.bodies("old"), ["mine"])


class ReturnTest(TakenNameTestCase):
    """The first session comes back with the name that it chose."""

    NAME = "reviewer"
    AFTER = "pid_999999992_2"

    def setUp(self) -> None:
        super().setUp()
        self.hook("claude", A)
        self.call(self.server("claude"), "bus_register", name=self.NAME)
        self.hook("claude", A)
        self.db.send_message(SENDER, self.NAME, "for A")

    def take(self) -> None:
        self.away(self.NAME, session_agent_id("claude", A))
        self.hook("codex", B)
        text = self.call(self.server("codex"), "bus_register", {"sessionId": B}, name=self.NAME)
        self.assertIn("Registered as `reviewer`", text)
        self.hook("codex", B)

    def owner(self) -> str:
        return str(self.agents()[self.NAME]["metadata"]["session_id"])

    def test_it_gets_its_messages_under_its_automatic_name(self) -> None:
        self.take()
        self.db.send_message(SENDER, self.NAME, "for B")
        received = json.dumps(self.hook("claude", A, process=self.AFTER))
        self.assertIn("for A", received)
        self.assertNotIn("for B", received)
        self.assertIn("took the name `reviewer`", received)
        self.assertEqual(self.owner(), B)
        server = self.server("claude", self.AFTER)
        self.assertEqual(self.name_of(server), session_agent_id("claude", A))
        self.assertIn("for B", json.dumps(self.hook("codex", B)))
        self.assertNotIn("took the name", json.dumps(self.hook("claude", A, process=self.AFTER)))

    def test_the_end_of_a_turn_leaves_the_name_too(self) -> None:
        self.take()
        self.hook("claude", A, event="Stop", process=self.AFTER)
        self.assertEqual(self.owner(), B)
        self.assertEqual(self.agents()[session_agent_id("claude", A)]["status"], "idle")

    def test_a_tool_called_first_leaves_the_name_too(self) -> None:
        self.take()
        server = self.server("claude")
        self.assertIn("took the name `reviewer`", self.call(server, "bus_check_inbox"))
        self.assertIn("for A", self.call(server, "bus_check_inbox"))
        self.assertEqual(self.owner(), B)

    def test_it_takes_its_name_back_when_the_other_is_gone(self) -> None:
        self.take()
        self.db.send_message(SENDER, self.NAME, "for B")
        self.away(self.NAME)
        received = json.dumps(self.hook("claude", A, process=self.AFTER))
        self.assertIn("for A", received)
        self.assertNotIn("for B", received)
        self.assertEqual(self.owner(), A)

    def test_an_owner_without_identifier_keeps_the_name_too(self) -> None:
        self.away(self.NAME, session_agent_id("claude", A))
        self.db.touch_agent("new", repo="second")
        self.db.register_agent(self.NAME, repo="second", previous_id="new")
        self.db.send_message(SENDER, self.NAME, "for B")
        received = json.dumps(self.hook("claude", A, process=self.AFTER))
        self.assertIn("for A", received)
        self.assertNotIn("for B", received)
        self.assertEqual(self.bodies(self.NAME), ["for B"])
        self.assertEqual(self.topics(self.NAME), ["second"])

    def test_a_subagent_that_comes_back_first(self) -> None:
        self.take()
        self.hook("claude", A, process=self.AFTER, agent_id="a1")
        self.assertEqual(self.owner(), B)
        self.assertIn("for A", json.dumps(self.hook("claude", A, process=self.AFTER)))

    def test_nothing_changes_when_nobody_took_it(self) -> None:
        self.away(self.NAME)
        self.assertIn("for A", json.dumps(self.hook("claude", A, process=self.AFTER)))
        self.assertEqual(self.name_of(self.server("claude", self.AFTER)), self.NAME)

    def test_a_fixed_name_of_the_configuration_is_never_refused(self) -> None:
        self.config.write_text(
            json.dumps({**json.loads(self.config.read_text(encoding="utf-8")), "agent_id": "fixed"}), encoding="utf-8"
        )
        for session in (A, B, A):
            self.hook("claude", session, process=PROCESS)
        self.assertEqual(self.agents()["fixed"]["metadata"]["session_id"], A)


if __name__ == "__main__":
    unittest.main()
