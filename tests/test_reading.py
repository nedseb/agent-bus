"""The lifecycle of a message, read through one reading: states computed once, and "delivered" said once."""

from __future__ import annotations

import json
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
