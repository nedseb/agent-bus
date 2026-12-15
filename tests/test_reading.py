"""The lifecycle of a message, read through one reading: states computed once, and "delivered" said once."""

from __future__ import annotations

import json
from typing import Any
from unittest import mock

from agent_bus import lifetime
from agent_bus.user import USER
from tests.test_lifetime import A, B, LifetimeTest


class ReadingTest(LifetimeTest):
    def row(self, conn: object, number: int) -> object:
        return conn.execute("SELECT * FROM messages WHERE id = ?", (number,)).fetchone()  # type: ignore[attr-defined]

    def test_a_reading_computes_the_state_of_a_request_once(self) -> None:
        question = self.send(A, USER, "Which colour?", expects_reply="one")
        with (
            self.db.reading() as conn,
            mock.patch.object(lifetime, "message_status", wraps=lifetime.message_status) as computed,
        ):
            reading = lifetime.Reading(conn, self.now)
            row = self.row(conn, question)
            first = reading.status(row)
            self.assertTrue(reading.waits(row))
            self.assertTrue(reading.active(question), "a question to the user keeps its conversation active")
            self.assertEqual(reading.status(row), first)
        self.assertEqual([call.args[1]["id"] for call in computed.call_args_list], [question])
        self.assertEqual(first["state"], "unread")

    def test_delivered_says_what_the_sql_says(self) -> None:
        old = self.send(A, B, "Friday")
        seen = self.send(B, A, "read on Friday", reply_to=old)
        archived = self.send(A, B, "never answered")
        self.later(63, A, B)
        reply = self.send(B, A, "Monday", reply_to=seen)
        recent = self.send(A, B, "today")
        with self.db.reading() as conn:
            reading = lifetime.Reading(conn, self.now)
            sql = {
                row["id"]
                for row in conn.execute(
                    f"SELECT m.id FROM messages m WHERE {lifetime._DELIVERED}",
                    {"active": json.dumps(sorted(lifetime.active(conn, self.now)))},
                )
            }
            by_reading = {
                number for number in (old, seen, archived, reply, recent) if reading.delivered(self.row(conn, number))
            }
        self.assertEqual(sql, {reply, recent})
        self.assertEqual(by_reading, sql)

    def test_the_page_and_the_history_compute_each_state_once(self) -> None:
        question = self.send(A, USER, "Which colour?", expects_reply="one")
        self.send(A, B, "Can you review?", expects_reply="one")
        operations = {
            "page": lambda: self.state(question),
            "history": lambda: self.db.list_messages(A),
        }
        for name, operation in operations.items():
            with (
                self.subTest(name),
                mock.patch.object(lifetime, "_recipient_status", wraps=lifetime._recipient_status) as computed,
            ):
                operation()
                done = [(call.args[1]["id"], call.args[2]) for call in computed.call_args_list]
                self.assertEqual(len(done), len(set(done)), done)


class PageFactsTest(LifetimeTest):
    """What the page is told, so that it does not compute the lifecycle again."""

    @staticmethod
    def message(sender: str, state: str, expects: str = "one") -> dict[str, Any]:
        return {"from_agent": sender, "expects_reply": expects, "status": {"state": state}}

    def settleable(self, sender: str, state: str, archived: bool, expects: str = "one") -> bool:
        message = self.message(sender, state, expects)
        return lifetime.settleable(message, message["status"], archived)

    def test_only_an_open_question_of_the_user_can_be_settled_in_an_active_conversation(self) -> None:
        self.assertTrue(self.settleable(USER, "waiting", False))
        self.assertTrue(self.settleable(USER, "unread", False))
        self.assertFalse(self.settleable(USER, "closed", False))
        self.assertFalse(self.settleable(USER, "nobody", False), "nobody received it")
        self.assertFalse(self.settleable(USER, "waiting", True), "archived")
        self.assertFalse(self.settleable(USER, "unread", False, expects=""), "not a question")
        self.assertFalse(self.settleable("claude@pc:a", "waiting", False))

    def test_what_a_recipient_did(self) -> None:
        def key(
            sender: str, state: str, read: bool, reply: str = "", agent: str = "codex@pc:c", expects: str = "one"
        ) -> str:
            message = self.message(sender, state, expects)
            return lifetime.reading_key(message, message["status"], {"agent_id": agent, "read": read, "reply": reply})

        self.assertEqual(key(USER, "closed", False), "personSettledUnread")
        self.assertEqual(key(USER, "waiting", False), "personUnread")
        self.assertEqual(key("claude@pc:a", "closed", False), "personUnread")
        self.assertEqual(key(USER, "closed", True), "personRead")
        self.assertEqual(key(USER, "closed", True, "answered"), "personAnswered")
        self.assertEqual(key(USER, "closed", True, "needs_user"), "personNeedsUser")
        self.assertEqual(key(USER, "", True, expects=""), "personReadOnly")
        self.assertEqual(key("claude@pc:a", "waiting", True, agent=USER), "youRead")
        self.assertEqual(key("claude@pc:a", "waiting", False, agent=USER), "youUnread")
        self.assertEqual(key("claude@pc:a", "waiting", True, "answered", agent=USER), "youAnswered")

    def test_the_page_is_told_and_agents_are_not(self) -> None:
        question = self.send(USER, B, "Which colour?", expects_reply="one")
        (shown,) = self.state(question)["open"]["messages"]
        self.assertTrue(shown["settleable"])
        self.assertEqual([r["reading"] for r in shown["status"]["recipients"]], ["personUnread"])
        (told,) = self.db.list_messages(B)
        self.assertNotIn("settleable", told)
        self.assertNotIn("reading", told["status"]["recipients"][0])
