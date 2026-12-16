"""Tests for who the user can wake: the rule that the page announces and that sending applies."""

from __future__ import annotations

from typing import Any

from agent_bus import waking
from agent_bus.address import build_address
from tests import clock
from tests.sessions import session_id
from tests.test_conversations import ConversationTestCase
from tests.test_web import TOKEN


class WakingTestCase(ConversationTestCase):
    def reasons(self, to: str, **query: Any) -> dict[str, str]:
        return {r["agent"]: r["reason"] for r in self.announce(to, **query)["recipients"]}

    def announce(self, to: str, **query: Any) -> dict[str, Any]:
        fields = "".join(f"&{name}={value}" for name, value in query.items())
        reply = self.request("GET", f"/web/recipients?to={to.replace('#', '%23')}{fields}", cookie=self.cookie)
        self.assertEqual(reply.status, 200, reply.raw)
        found = reply.json
        assert isinstance(found, dict)
        return found


class DaemonsTest(WakingTestCase):
    def test_a_machine_is_heard_for_a_minute_for_each_kind_of_client(self) -> None:
        daemons, now = waking.Daemons(), 1000.0
        daemons.heard("h", "codex", now)
        self.assertTrue(daemons.alive("h", "codex", now + waking.DAEMON_SECONDS))
        self.assertFalse(daemons.alive("h", "codex", now + waking.DAEMON_SECONDS + 1))
        self.assertFalse(daemons.alive("h", "claude", now))
        self.assertFalse(daemons.alive("other", "codex", now))

    def test_the_extension_of_vs_code_says_nothing_of_the_wake_daemon(self) -> None:
        self.session("copilot-vscode@h:v", "sv", status="idle")
        reply = self.request("GET", "/api/wake/pending?hostname=h&client_type=copilot-vscode", token=TOKEN)
        self.assertEqual(reply.status, 200)
        self.assertEqual(self.reasons("codex@h:b"), {"codex@h:b": "no_daemon"})
        self.request("GET", "/api/wake/pending?hostname=h&client_type=codex", token=TOKEN)
        self.assertEqual(self.reasons("codex@h:b"), {"codex@h:b": ""})


class RecipientsTestCase(WakingTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.execute("UPDATE agents SET hostname = 'h'")
        self.daemons()

    def daemons(self) -> None:
        """The wake daemons of the machine ask for work."""
        for client in ("claude", "codex"):
            self.server.daemons.heard("h", client, self.clock())

    def away(self, *agents: str, hours: float = 25.0) -> None:
        clock.away(self.db, self.clock, *agents, hours=hours, signs=[self.daemons])

    def add(self, agent_id: str, status: str = "idle", repo: str = "wiki", **meta: Any) -> None:
        self.session(agent_id, f"s-{agent_id}", repo=repo, status=status)
        if meta:
            self.db.touch_agent(agent_id, metadata_update=meta)

    def written(self, to: str, **fields: Any) -> int:
        reply = self.request("POST", "/web/send", {"to": to, "body": "x", **fields}, cookie=self.cookie)
        self.assertEqual(reply.status, 200, reply.raw)
        return int(reply.json["id"])

    def one(self, message: int) -> dict[str, Any]:
        (found,) = [m for m in self.db.list_messages(limit=100) if m["id"] == message]
        return found


class RecipientsTest(RecipientsTestCase):
    def test_one_reason_per_session_that_cannot_be_woken(self) -> None:
        self.add("claude@h:gone")
        self.away("claude@h:gone")
        self.add("claude@h:busy", status="busy")
        self.add("claude@h:watched", watching_at=self.clock())
        self.add("opencode@h:o")
        self.add("copilot-vscode@h:v")
        self.add("claude@h:new")
        self.execute("UPDATE agents SET metadata = '{}' WHERE agent_id = 'claude@h:new'")
        self.add("copilot-cli@h:c")  # no wake daemon asks for Copilot CLI on this machine
        self.assertEqual(
            self.reasons("#wiki"),
            {
                "claude@h:busy": "working",
                "claude@h:new": "no_resume",
                "claude@h:watched": "watching",
                "codex@h:b": "",
                "copilot-cli@h:c": "no_daemon",
                "copilot-vscode@h:v": "direct_only",
                "opencode@h:o": "client",
            },
        )
        self.assertEqual(self.reasons("claude@h:gone"), {"claude@h:gone": "absent"})
        self.assertLessEqual(set(self.reasons("#wiki").values()) - {""}, set(waking.REASONS))

    def test_what_a_wake_up_means(self) -> None:
        self.add("claude@h:idle")
        self.add("copilot-vscode@h:v")
        found = {r["agent"]: (r["wake"], r["background"], r["key"]) for r in self.announce("#wiki")["recipients"]}
        self.assertEqual(found["claude@h:idle"], ("yes", True, session_id("claude@h:idle", "s-claude@h:idle")))
        self.assertEqual(found["codex@h:b"][:2], ("yes", False))
        self.assertEqual(found["copilot-vscode@h:v"][:2], ("", False))
        self.assertEqual(self.announce("copilot-vscode@h:v")["recipients"][0]["wake"], "maybe")

    def test_a_closed_window_can_be_woken(self) -> None:
        self.add("claude@h:closed")
        self.db.sign_of_life("1/claude/9")
        self.db.link_session("1/claude/9", session_id("claude@h:closed", "s-claude@h:closed"))
        self.away(hours=1)  # the window gave no sign of life for an hour
        found = self.announce("claude@h:closed")["recipients"]
        self.assertEqual([(r["wake"], r["reason"], r["background"]) for r in found], [("yes", "", True)])

    def test_the_recipients_are_those_that_sending_stores(self) -> None:
        self.add("claude@h:idle")
        self.add("claude@h:away")
        self.away("claude@h:away")
        announced = sorted(r["agent"] for r in self.announce("all")["recipients"])
        message = self.written("all")
        stored = sorted(r["agent_id"] for r in self.one(message)["status"]["recipients"])
        self.assertEqual(announced, stored)
        self.assertEqual(self.announce("all")["nobody"], False)

    def test_a_target_that_reaches_nobody(self) -> None:
        self.db.join_topic("claude@h:a", "empty", create=True)
        self.db.leave_topic("claude@h:a", "empty")
        self.assertEqual(self.announce("#empty"), {"recipients": [], "nobody": True, "background": False})

    def test_whether_a_wake_up_runs_in_the_background(self) -> None:
        self.add("claude@h:idle")
        self.add("claude@h:busy", status="busy")
        self.assertTrue(self.announce("claude@h:idle")["background"])
        self.assertFalse(self.announce("codex@h:b")["background"], "Codex shows the turn in its window")
        self.assertFalse(self.announce("claude@h:busy")["background"], "a session at work cannot be woken")
        self.assertTrue(self.announce("#wiki")["background"])

    def test_a_reply_goes_to_its_author_even_under_a_shared_name(self) -> None:
        one, two = "aaaa1111-0000-4000-8000-000000000001", "aaaa1111-0000-5000-8000-000000000002"
        shared = build_address("claude", "h", one)
        self.db.register_agent(shared, "claude", "h", "wiki", "", "idle", {"session_id": one})
        self.db.register_agent(
            build_address("claude", "h", two, 12), "claude", "h", "wiki", "", "idle", {"session_id": two}
        )
        question = self.send(shared, "user", expects_reply="one")
        reply = self.request("GET", f"/web/recipients?to={shared}", cookie=self.cookie)
        self.assertEqual(reply.json, {"error": "ambiguous_recipient"})
        found = self.announce(shared, reply_to=question)["recipients"]
        self.assertEqual([r["key"] for r in found], [one])

    def test_bad_targets_are_refused(self) -> None:
        for to, code in (("", "bad_request"), ("nobody@h", "unknown_recipient"), ("%23nothing", "unknown_topic")):
            with self.subTest(to=to):
                reply = self.request("GET", f"/web/recipients?to={to}", cookie=self.cookie)
                self.assertEqual(reply.json, {"error": code})
        self.assertEqual(self.request("GET", "/web/recipients?to=all").status, 401)
        self.assertEqual(self.request("GET", "/web/recipients?to=all", token=TOKEN).status, 401)


class SendWakeTest(RecipientsTestCase):
    def pending(self) -> list[tuple[str, int]]:
        return sorted(
            (w["agent"]["agent_id"], m["id"])
            for w in self.db.fetch_wake_pending("h", grace_seconds=0)
            for m in w["messages"]
        )

    def keys(self, to: str) -> list[str]:
        return [r["key"] for r in self.announce(to)["recipients"] if r["wake"]]

    def test_only_the_announced_sessions_are_woken(self) -> None:
        self.add("claude@h:idle")
        self.add("claude@h:other")
        announced = [k for k in self.keys("#wiki") if k != session_id("claude@h:other", "s-claude@h:other")]
        message = self.written("#wiki", wake=[*announced, "not-a-recipient", 3])
        self.assertEqual(self.pending(), [("claude@h:idle", message), ("codex@h:b", message)])

    def test_a_session_that_became_idle_after_the_preview_is_not_woken(self) -> None:
        self.add("claude@h:busy", status="busy")
        announced = self.keys("#wiki")
        self.add("claude@h:busy", status="idle")
        message = self.written("#wiki", wake=announced)
        self.assertEqual(self.pending(), [("codex@h:b", message)])
        self.assertIn(message, [m["id"] for m in self.db.fetch_inbox("claude@h:busy")])

    def test_a_session_that_started_working_is_not_woken_later(self) -> None:
        announced = self.keys("#wiki")
        self.add("codex@h:b", status="busy")
        message = self.written("#wiki", wake=announced)
        self.add("codex@h:b", status="idle")
        self.assertEqual(self.pending(), [])
        self.assertIn(message, [m["id"] for m in self.db.fetch_inbox("codex@h:b")])

    def test_one_session(self) -> None:
        nothing = self.written("codex@h:b", wake=["someone-else"])
        woken = self.written("codex@h:b", wake=self.keys("codex@h:b"))
        self.assertEqual(self.pending(), [("codex@h:b", woken)])
        self.assertNotEqual(nothing, woken)

    def test_the_old_form_of_the_wake_up_is_refused(self) -> None:
        reply = self.request("POST", "/web/send", {"to": "#wiki", "body": "x", "wake": True}, cookie=self.cookie)
        self.assertEqual(reply.json, {"error": "bad_request"})

    def test_a_question_settled_after_its_selection_is_not_claimed(self) -> None:
        message = self.written("codex@h:b", wake=self.keys("codex@h:b"), expects_reply="one")
        self.assertEqual(self.pending(), [("codex@h:b", message)])
        self.db.settle(message)
        self.assertEqual(self.db.claim_messages("codex@h:b", [message])[1], [])
