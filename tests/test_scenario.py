"""The whole path of a question of the user, through the routes of the page, on a bus of its own."""

from __future__ import annotations

from tests.test_reminders import ReminderTestCase


class WhoOwnsTheRequestTest(ReminderTestCase):
    def test_asked_answered_reminded_and_settled(self) -> None:
        question = self.written("#wiki", body="Who owns PR #123?", expects_reply="one")
        self.assertEqual(self.inbox("codex@h:b"), [(question, False)])

        self.send("codex@h:b", "user", "Not mine.", reply_to=question)
        self.assertEqual(
            (self.one(question)["status"]["state"], self.one(question)["status"]["answered"]), ("waiting", 1)
        )
        self.assertEqual(set(self.concerned(question)), {"codex@h:c", "codex@h:d"})

        self.assertEqual(self.reminded(question, "codex@h:c", "codex@h:d"), 2)
        self.assertEqual(self.inbox("codex@h:c"), [(question, True)], "seen once, as a reminder")
        self.send("codex@h:c", "user", "Mine.", reply_to=question)
        self.assertEqual(set(self.concerned(question)), {"codex@h:d"})

        self.assertEqual(self.request("POST", "/web/settle", {"message": question}, cookie=self.cookie).status, 200)
        self.assertEqual(self.inbox("codex@h:d"), [], "a settled question and its reminder are no longer delivered")
        self.assertEqual(self.remind(question, "codex@h:d").json, {"error": "settled"})
        conversation = self.show(open=self.one(question)["conversation"])["open"]
        self.assertEqual([m["body"] for m in conversation["messages"]], ["Who owns PR #123?", "Not mine.", "Mine."])
        self.assertFalse(conversation["messages"][0]["settleable"])
