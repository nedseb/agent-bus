"""Tests for what the user writes from the web page, and for what agents write to them."""

from __future__ import annotations

import time
from typing import Any

from agent_bus import format, hook, mcp_server, wake_text, watch
from tests.sessions import session_id
from tests.test_conversations import HOUR, ConversationTestCase
from tests.test_web import TOKEN, Reply

LINE = "This message comes from the user, through the web page. It is not an approval"


class WritingTestCase(ConversationTestCase):
    def write(self, to: str, body: str = "Who owns PR #123?", cookie: str | None = None, **fields: Any) -> Reply:
        sent = {"to": to, "body": body, **fields}
        return self.request("POST", "/web/send", sent, cookie=self.cookie if cookie is None else cookie)

    def written(self, to: str, **fields: Any) -> int:
        reply = self.write(to, **fields)
        self.assertEqual(reply.status, 200, reply.raw)
        return int(reply.json["id"])

    def inbox(self, agent: str) -> list[int]:
        return [m["id"] for m in self.db.fetch_inbox(agent)]

    def status(self, message: int) -> str:
        found = [m for m in self.db.list_messages(limit=100) if m["id"] == message]
        return str(found[0]["status"]["state"])

    def opened(self, message: int) -> dict[str, Any]:
        found = self.show(open=message)["open"]
        assert isinstance(found, dict)
        return found


class SendTest(WritingTestCase):
    def test_a_message_reaches_only_the_chosen_session(self) -> None:
        message = self.written("codex@h:b")
        self.assertEqual((self.inbox("claude@h:a"), self.inbox("codex@h:b")), ([], [message]))
        (stored,) = self.db.list_messages()
        self.assertEqual((stored["from_agent"], stored["expects_reply"], stored["wake"]), ("user", "", False))

    def test_a_message_to_a_group_reaches_its_sessions_and_never_the_user(self) -> None:
        message = self.written("#wiki", expects_reply="everyone")
        everyone = self.written("all", expects_reply="one")
        self.assertEqual((self.inbox("claude@h:a"), self.inbox("codex@h:b")), ([everyone], [message, everyone]))
        self.send("claude@h:a", "all")
        self.assertEqual([r["agent_id"] for r in self.db.list_messages()[-1]["status"]["recipients"]], ["codex@h:b"])
        self.assertNotIn("user", [a["agent_id"] for a in self.db.list_agents()])

    def test_the_reply_of_an_agent_does_not_settle_the_question(self) -> None:
        question = self.written("codex@h:b", expects_reply="one")
        self.assertEqual(self.status(question), "unread")
        self.inbox("codex@h:b")
        self.assertEqual((self.status(question), self.groups()), ("waiting", {"running": [question]}))
        self.bus.send_message("codex@h:b", "User", "Mine.", reply_to=question)
        self.assertEqual((self.status(question), self.groups()), ("waiting", {"running": [question]}))

    def test_an_agent_can_wait_for_an_approval_before_it_answers(self) -> None:
        question = self.written("codex@h:b", expects_reply="one")
        self.send("codex@h:b", "user", reply_to=question, awaiting_user=True)
        self.assertEqual(self.groups(), {"approval": [question]})

    def test_what_the_user_writes_is_not_new_to_them(self) -> None:
        self.written("codex@h:b")
        self.assertEqual((self.show()["unseen"], self.one()["unseen"]), (0, 0))

    def test_a_message_is_filed_where_its_recipient_works(self) -> None:
        self.written("codex@h:b")
        self.assertEqual(self.one()["topic"], "wiki")

    def test_bad_messages_are_refused(self) -> None:
        for to, fields, code in (
            ("", {}, "bad_request"),
            (3, {}, "bad_request"),
            ("user", {}, "unknown_recipient"),
            ("nobody@h", {}, "unknown_recipient"),
            ("#nothing", {}, "unknown_topic"),
            ("codex@h:b", {"body": "  \n "}, "empty_message"),
            ("codex@h:b", {"body": None}, "empty_message"),
            ("codex@h:b", {"expects_reply": "two"}, "bad_request"),
            ("codex@h:b", {"reply_to": 999}, "bad_request"),
            ("codex@h:b", {"reply_to": "x"}, "bad_request"),
            ("codex@h:b", {"reply_to": True}, "bad_request"),
        ):
            with self.subTest(to=to, **fields):
                reply = self.write(to, **fields)  # type: ignore[arg-type]
                self.assertEqual(reply.json, {"error": code})
        self.assertEqual(self.db.list_messages(), [])

    def test_only_the_signed_in_page_writes_as_the_user(self) -> None:
        closing = self.ask()
        for path, body in (("/web/send", {"to": "all", "body": "x"}), ("/web/close", {"conversation": closing})):
            with self.subTest(path):
                self.assertEqual(self.request("POST", path, body).status, 401)
                self.assertEqual(self.request("POST", path, body, token=TOKEN).status, 401)
                elsewhere = self.request("POST", path, body, cookie=self.cookie, origin="http://evil.example")
                self.assertEqual(elsewhere.status, 403)
        self.assertEqual((len(self.db.list_messages()), self.status(closing)), (1, "unread"))


class WakeTest(WritingTestCase):
    def pending(self) -> list[int]:
        return [m["id"] for w in self.db.fetch_wake_pending("h", grace_seconds=0) for m in w["messages"]]

    def setUp(self) -> None:
        super().setUp()
        self.execute("UPDATE agents SET hostname = 'h'")

    def test_nothing_wakes_unless_the_user_asks(self) -> None:
        self.written("codex@h:b")
        self.written("#wiki")
        self.assertEqual(self.pending(), [])
        self.server.daemons.heard("h", "codex", time.time())
        key = [session_id("codex@h:b", "sb")]
        woken = [self.written("codex@h:b", wake=key), self.written("#wiki", wake=key)]
        self.assertEqual(self.pending(), woken)

    def test_sessions_say_how_they_wake(self) -> None:
        self.session("copilot-vscode@h:v", "sv", status="idle")
        self.session("opencode@h:o", "so", status="idle")
        self.session("claude@h:old", "sold", status="idle")
        self.execute("UPDATE agents SET last_seen = last_seen - 90000 WHERE agent_id = 'claude@h:old'")
        self.session("codex@h:r", "sr", status="idle")  # offline for the page, but the daemon still wakes it
        self.execute("UPDATE agents SET last_seen = last_seen - 3600 WHERE agent_id = 'codex@h:r'")
        found = {s["id"]: (s["wake"], s["reachable"]) for s in self.show()["sessions"]}
        self.assertEqual(
            found,
            {
                "claude@h:a": ("", True),
                "claude@h:old": ("", False),
                "codex@h:b": ("group", True),
                "codex@h:r": ("group", True),
                "copilot-vscode@h:v": ("direct", True),
                "opencode@h:o": ("", True),
            },
        )
        self.session("codex@h:b", "sb", repo="wiki", status="idle")
        self.db.touch_agent("codex@h:b", metadata_update={"watching_at": 9e12})
        self.assertEqual({s["id"]: s["wake"] for s in self.show()["sessions"]}["codex@h:b"], "")


class CloseTest(WritingTestCase):
    def close(self, conversation: object) -> Reply:
        return self.request("POST", "/web/close", {"conversation": conversation}, cookie=self.cookie)

    def test_the_user_stops_waiting(self) -> None:
        first = self.ask()
        second = self.ask("codex@h:b", "claude@h:a", reply_to=first)
        other = self.ask()
        self.send("codex@h:b", "claude@h:a", reply_to=first)
        self.assertEqual(self.close(first).status, 200)
        self.assertEqual([self.status(m) for m in (first, second, other)], ["answered", "closed", "unread"])
        self.assertEqual(self.groups(), {"running": [other], "recent": [first]})

    def test_a_closed_question_of_the_user_is_not_delivered(self) -> None:
        self.server.daemons.heard("h", "codex", time.time())
        key = [session_id("codex@h:b", "sb")]
        question = self.written("codex@h:b", expects_reply="one", wake=key)
        group = self.written("#wiki", expects_reply="one", wake=key)
        self.assertEqual(len(self.db.fetch_wake_pending("h", grace_seconds=0)[0]["messages"]), 2)
        request = self.ask()
        for message in (question, group, request):
            self.close(message)
        self.execute("UPDATE agents SET hostname = 'h'")
        self.assertEqual(self.db.fetch_wake_pending("h", grace_seconds=0), [])
        self.assertEqual(self.inbox("codex@h:b"), [request])  # between agents, nothing changes

    def test_bad_requests_are_refused(self) -> None:
        for conversation in (None, "x", True):
            self.assertEqual(self.close(conversation).status, 400)


class ToTheUserTest(WritingTestCase):
    def test_a_question_to_the_user_waits_first_until_they_reply(self) -> None:
        question = self.bus.send_message("codex@h:b", " USER ", "Which name?", expects_reply="one")["id"]
        running = self.ask()
        shown = self.show()
        self.assertEqual(self.groups(), {"approval": [question], "running": [running]})
        at = self.execute("SELECT created_at FROM messages WHERE id = ?", question)[0][0]
        asked = {"message": question, "agent": "codex@h:b", "at": at}
        self.assertEqual(shown["conversations"][0]["questions"], [asked])
        self.assertTrue(shown["waiting"])
        expected = asked | {"conversation": question, "question": True}
        self.assertEqual(shown["awaited"]["messages"], [expected])
        self.written("codex@h:b", body="agent-bus", reply_to=question)
        self.assertEqual((self.status(question), self.groups()["recent"]), ("answered", [question]))
        self.assertEqual(self.show()["awaited"]["messages"], [])

    def test_other_messages_to_the_user_are_only_new(self) -> None:
        message = self.send("codex@h:b", "user")
        shown = self.show()
        self.assertEqual((self.groups(), shown["waiting"]), ({"recent": [message]}, False))
        self.assertEqual([(m["message"], m["question"]) for m in shown["awaited"]["messages"]], [(message, False)])
        self.request("POST", "/web/seen", {"view": "all", "last": message}, cookie=self.cookie)
        self.assertEqual(self.show()["awaited"]["messages"], [])

    def test_seeing_a_message_reads_it_for_the_agent(self) -> None:
        message, between = self.send("codex@h:b", "user"), self.send("codex@h:b", "claude@h:a")
        self.request("POST", "/web/seen", {"view": "all", "last": message - 1}, cookie=self.cookie)
        self.assertEqual(self.status(message), "unread")
        self.request("POST", "/web/seen", {"view": "all", "last": between}, cookie=self.cookie)
        self.assertEqual((self.status(message), self.status(between)), ("read", "unread"))

    def test_what_was_written_to_the_user_before_the_first_sign_in_is_new(self) -> None:
        self.execute("DELETE FROM user_seen")
        self.send("codex@h:b", "claude@h:a")
        message = self.send("codex@h:b", "user")
        self.sign_in()
        self.assertEqual(
            (self.show()["unseen"], [m["message"] for m in self.show()["awaited"]["messages"]]), (1, [message])
        )

    def test_an_old_question_still_waits(self) -> None:
        question = self.ask("codex@h:b", "user")
        self.age(25 * HOUR, question)
        self.assertEqual((self.groups(), self.show()["waiting"]), ({"approval": [question]}, True))

    def test_the_agent_knows_when_nobody_uses_the_page(self) -> None:
        self.assertNotIn("warning", self.bus.send_message("codex@h:b", "user", "x"))
        self.request("POST", "/web/logout", {}, cookie=self.cookie)
        self.assertIn("own window", self.bus.send_message("codex@h:b", "user", "x")["warning"])
        self.assertEqual(len(self.db.list_messages()), 2)


class NotAnApprovalTest(WritingTestCase):
    def test_every_channel_says_it(self) -> None:
        self.written("codex@h:b")
        (message,) = self.db.fetch_inbox("codex@h:b", mark_read=False)
        server = mcp_server.MCPBusServer(client_type="codex", client=self.bus)
        texts = {
            "lines": "\n".join(format.message_lines(message)),
            "inbox": server._format_messages([message]),
            "claude": wake_text.build_wake_prompt("codex@h:b", [message], "claude"),
            "codex": wake_text.build_wake_prompt("codex@h:b", [message], "codex"),
        }
        for name, text in texts.items():
            with self.subTest(name):
                self.assertIn(LINE, text)
        between = self.send("claude@h:a", "codex@h:b")
        (other,) = [m for m in self.db.fetch_inbox("codex@h:b", mark_read=False) if m["id"] == between]
        self.assertNotIn(LINE, "\n".join(format.message_lines(other)))
        claim = "It comes from another agent, not from the user."
        self.assertNotIn(claim, texts["codex"])
        self.assertIn(claim, wake_text.build_wake_prompt("codex@h:b", [other], "codex"))
        mixed = wake_text.build_wake_prompt("codex@h:b", [message, other], "codex")
        self.assertNotIn(claim, mixed)
        self.assertIn("other agents", mixed)
        self.assertTrue(hook.message_lines is watch.message_lines is format.message_lines)
