"""Tests for the questions of the user: they wait until the user settles them, and name the absent sessions."""

from __future__ import annotations

from typing import Any

from tests.sessions import session_id
from tests.test_conversations import HOUR
from tests.test_user_writes import WritingTestCase
from tests.test_web import Reply

DAY = 24 * HOUR
GONE = "codex@h:c"


class SettleTestCase(WritingTestCase):
    def settle(self, message: object, cookie: str | None = None) -> Reply:
        return self.request(
            "POST", "/web/settle", {"message": message}, cookie=self.cookie if cookie is None else cookie
        )

    def answered(self, message: int) -> int:
        found = [m for m in self.db.list_messages(limit=100) if m["id"] == message]
        return int(found[0]["status"]["answered"])

    def message(self, conversation: int, message: int) -> dict[str, Any]:
        (found,) = [m for m in self.opened(conversation)["messages"] if m["id"] == message]
        assert isinstance(found, dict)
        return found


class OpenUntilSettledTest(SettleTestCase):
    def test_a_reply_that_solves_nothing_leaves_the_question_open(self) -> None:
        question = self.written("all", expects_reply="one")
        self.send("codex@h:b", "user", "Not mine.", reply_to=question)
        self.assertEqual((self.status(question), self.answered(question)), ("waiting", 1))
        self.assertEqual(self.groups(), {"running": [question]})
        self.assertEqual(self.inbox("claude@h:a"), [question], "the others still receive it")

    def test_requests_between_agents_keep_their_rule(self) -> None:
        request = self.ask()
        self.send("codex@h:b", "claude@h:a", reply_to=request)
        self.assertEqual(self.status(request), "answered")

    def test_the_user_settles_one_question(self) -> None:
        first = self.written("codex@h:b", expects_reply="one")
        reply = self.send("codex@h:b", "user", "Not mine.", reply_to=first)
        second = self.written("codex@h:b", body="Who then?", expects_reply="one", reply_to=reply)
        self.assertEqual(self.settle(first).status, 200)
        self.assertEqual([self.status(m) for m in (first, second)], ["closed", "unread"])
        self.send("codex@h:b", "user", "Still not mine.", reply_to=first)
        self.assertEqual(self.status(first), "closed", "a reply after settling changes nothing")

    def test_settled_before_it_was_read(self) -> None:
        question = self.written("all", expects_reply="everyone")
        self.settle(question)
        recipients = self.message(question, question)["status"]["recipients"]
        self.assertEqual(
            [(r["agent_id"], r["read"]) for r in recipients], [("claude@h:a", False), ("codex@h:b", False)]
        )
        self.assertEqual(self.message(question, question)["status"]["state"], "closed")
        self.assertEqual(self.inbox("claude@h:a"), [])

    def test_only_questions_of_the_user_can_be_settled(self) -> None:
        request = self.ask()
        told = self.written("codex@h:b")
        for message, status in ((request, 404), (told, 404), (999, 404), ("x", 400), (None, 400), (True, 400)):
            self.assertEqual(self.settle(message).status, status, message)
        self.assertEqual(self.status(request), "unread")

    def test_only_the_signed_in_page_settles(self) -> None:
        question = self.written("codex@h:b", expects_reply="one")
        self.assertEqual(self.settle(question, cookie="").status, 401)
        self.assertEqual(self.status(question), "unread")


class AbsentTest(SettleTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.session(GONE, "sc", repo="docs", task="Old task")
        self.db.join_topic(GONE, "wiki", create=True)
        self.execute("UPDATE agents SET last_seen = last_seen - ? WHERE agent_id = ?", 2 * DAY, GONE)

    def absent(self, question: int) -> list[dict[str, Any]]:
        return list(self.message(question, question).get("absent", []))

    def test_absent_sessions_are_named(self) -> None:
        question = self.written("all", expects_reply="one")
        (gone,) = self.absent(question)
        self.assertEqual((gone["agent"], gone["repo"], gone["task"]), (GONE, "docs", "Old task"))
        self.assertGreater(gone["last_seen"], 0)
        self.assertEqual(self.absent(self.written("#wiki", expects_reply="one"))[0]["agent"], GONE)

    def test_a_session_that_comes_back_stays_listed_without_receiving_it(self) -> None:
        question = self.written("all", expects_reply="one")
        self.db.touch_agent(GONE, "codex", "h", "docs", {"session_id": "sc"})
        self.assertEqual([a["agent"] for a in self.absent(question)], [GONE])
        self.assertNotIn(question, self.inbox(GONE))

    def test_they_follow_a_session_that_gets_its_key(self) -> None:
        unnamed = "codex@h:e"
        self.db.touch_agent(unnamed, "codex", "h", "docs")  # its name is its key until the bus learns its session
        self.execute("UPDATE agents SET last_seen = last_seen - ? WHERE agent_id = ?", 2 * DAY, unnamed)
        question = self.written("all", expects_reply="one")
        self.db.touch_agent(unnamed, "codex", "h", "docs", {"session_id": session_id(unnamed, "se")})
        self.assertEqual([a["agent"] for a in self.absent(question)], [GONE, unnamed])

    def test_a_question_that_nobody_received_waits_for_nobody(self) -> None:
        self.db.join_topic(GONE, "alone", create=True)
        question = self.written("#alone", expects_reply="one")
        self.assertEqual(self.status(question), "nobody")
        self.assertEqual([a["agent"] for a in self.absent(question)], [GONE])
        self.assertNotIn("running", self.groups())

    def test_an_open_window_at_rest_is_not_absent(self) -> None:
        resting = "claude@h:d"
        metadata = {"session_id": session_id(resting, "sd")}
        self.db.touch_agent(resting, "claude", "h", "docs", metadata, process="h/claude/pid_1_1")
        self.db.sign_of_life("h/claude/pid_1_1")
        self.execute("UPDATE agents SET last_seen = last_seen - ? WHERE agent_id = ?", 2 * DAY, resting)
        question = self.written("all", expects_reply="one")
        self.assertEqual([a["agent"] for a in self.absent(question)], [GONE])
        self.assertIn(question, self.inbox(resting))

    def test_only_requests_to_a_group_name_them(self) -> None:
        request = self.ask(target="all")
        self.assertEqual([a["agent"] for a in self.absent(request)], [GONE])
        told = self.send("claude@h:a", "all", "For your information.")
        for message in (self.written("all"), self.written("codex@h:b", expects_reply="one"), told):
            self.assertNotIn("absent", self.message(message, message))

    def test_they_are_erased_with_the_question(self) -> None:
        self.written("all", expects_reply="one")
        self.execute("UPDATE messages SET created_at = created_at - ?", 31 * DAY)
        self.execute("UPDATE conversations SET last_at = last_at - ?", 31 * DAY)
        self.db.erase(30)
        self.assertEqual(self.execute("SELECT COUNT(*) FROM message_absent"), [(0,)])
