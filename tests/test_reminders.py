"""Tests for reminders: each one is a delivery of its own, of a question that the user asked from the page."""

from __future__ import annotations

from typing import Any

from agent_bus import format, topics, waking
from agent_bus.mcp_server import MCPBusServer
from agent_bus.wake_daemon import WakeDaemon
from tests.sessions import session_id
from tests.test_waking import RecipientsTestCase


class ReminderTestCase(RecipientsTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.add("codex@h:c")
        self.add("codex@h:d")

    def daemons(self) -> None:
        """The wake daemons of the machine ask for work, one of them handling reminders."""
        super().daemons()
        self.server.daemons.heard("h", "codex", self.clock(), reminders=True)

    def key(self, agent: str) -> str:
        sid = {"codex@h:b": "sb"}.get(agent, f"s-{agent}")
        return session_id(agent, sid)

    def remind(self, message: int, *agents: str, wake: tuple[str, ...] = (), **fields: Any) -> Any:
        sent = {"message": message, "sessions": [self.key(a) for a in agents], "wake": [self.key(a) for a in wake]}
        return self.request("POST", "/web/remind", sent | fields, cookie=self.cookie)

    def reminded(self, message: int, *agents: str, wake: tuple[str, ...] = ()) -> int:
        reply = self.remind(message, *agents, wake=wake)
        self.assertEqual(reply.status, 200, reply.raw)
        self.server.web._reminded.clear()  # past the limit of one minute
        return int(reply.json["reminded"])

    def concerned(self, message: int) -> dict[str, str]:
        reply = self.request("GET", f"/web/recipients?remind={message}", cookie=self.cookie)
        self.assertEqual(reply.status, 200, reply.raw)
        return {r["agent"]: r["reason"] for r in reply.json["recipients"]}

    def inbox(self, agent: str, **options: Any) -> list[tuple[int, bool]]:
        return [(m["id"], m.get("reminder", False)) for m in self.db.fetch_inbox(agent, **options)]

    def pending(self, reminders: bool = True) -> list[tuple[str, int, bool]]:
        found = []
        for item in self.db.fetch_wake_pending("h", grace_seconds=0, reminders=reminders):
            for m in item["messages"] + item.get("reminders", []):
                found.append((item["agent"]["agent_id"], m["id"], "reminder" in m))
        return sorted(found)

    def reminder_ids(self, agent: str) -> list[int]:
        return [
            m["reminder"]
            for item in self.db.fetch_wake_pending("h", grace_seconds=0, reminders=True)
            if item["agent"]["agent_id"] == agent
            for m in item.get("reminders", [])
        ]


class WhoTest(ReminderTestCase):
    def test_one_reply_is_enough(self) -> None:
        question = self.written("#wiki", expects_reply="one")
        self.inbox("codex@h:b")
        self.assertEqual(set(self.concerned(question)), {"codex@h:c", "codex@h:d"})
        self.assertEqual(self.reminded(question, "codex@h:b", "codex@h:c", "codex@h:d"), 2)

    def test_everyone_must_answer(self) -> None:
        question = self.written("#wiki", expects_reply="everyone")
        self.inbox("codex@h:b")
        (read_at,) = self.execute("SELECT read_at FROM message_reads WHERE agent_id = 'codex@h:b'")
        self.assertIn("codex@h:b", self.concerned(question))
        self.assertEqual(self.reminded(question, "codex@h:b"), 1)
        self.assertEqual(self.inbox("codex@h:b"), [(question, True)])
        self.assertEqual(self.inbox("codex@h:b"), [])
        self.assertEqual(self.execute("SELECT read_at FROM message_reads WHERE agent_id = 'codex@h:b'"), [read_at])
        self.assertEqual(self.one(question)["status"]["state"], "waiting")

    def test_a_recipient_that_replied_or_waits_for_its_user_is_left_out(self) -> None:
        question = self.written("#wiki", expects_reply="everyone")
        self.send("codex@h:b", "user", "Not mine", reply_to=question)
        self.send("codex@h:c", "user", "I ask my user", reply_to=question, awaiting_user=True)
        self.assertEqual(set(self.concerned(question)), {"codex@h:d"})
        self.assertEqual(self.reminded(question, "codex@h:b", "codex@h:c", "codex@h:d"), 1)

    def test_a_session_that_has_not_read_it_sees_it_once(self) -> None:
        question = self.written("#wiki", expects_reply="one")
        self.reminded(question, "codex@h:b")
        (delivered,) = self.db.fetch_inbox("codex@h:b", mark_read=False)
        self.assertTrue(format.message_lines(delivered)[0].startswith(f"- #{question} from `user` [Reminder]"))
        self.assertIn("[Reminder]", MCPBusServer._format_messages([delivered]).splitlines()[0])
        self.assertEqual(self.inbox("codex@h:b"), [(question, True)])
        self.assertEqual(self.inbox("codex@h:b"), [])

    def test_a_second_reminder_replaces_the_first(self) -> None:
        question = self.written("#wiki", expects_reply="one")
        self.reminded(question, "codex@h:b")
        self.reminded(question, "codex@h:b", wake=("codex@h:b",))
        self.assertEqual(self.execute("SELECT wake FROM message_reminders"), [(1,)])

    def test_a_key_that_is_not_a_recipient_is_ignored(self) -> None:
        question = self.written("codex@h:b", expects_reply="one")
        self.assertEqual(self.reminded(question, "codex@h:c", "codex@h:b"), 1)
        self.assertEqual(self.inbox("codex@h:c"), [])


class RefusedTest(ReminderTestCase):
    def test_the_limit_of_one_minute(self) -> None:
        question = self.written("#wiki", expects_reply="one")
        self.assertEqual(self.remind(question, "codex@h:b").status, 200)
        self.assertEqual(self.remind(question, "codex@h:c").json, {"error": "too_soon"})

    def test_a_settled_question(self) -> None:
        question = self.written("#wiki", expects_reply="one")
        self.db.settle(question)
        self.assertEqual(self.remind(question, "codex@h:b").json, {"error": "settled"})

    def test_a_question_that_nobody_received(self) -> None:
        self.db.join_topic("claude@h:a", "empty", create=True)
        self.db.leave_topic("claude@h:a", "empty")
        question = self.written("#empty", expects_reply="one")
        self.assertEqual(self.remind(question, "codex@h:b").json, {"error": "nobody"})

    def test_a_question_that_is_no_longer_delivered(self) -> None:
        question = self.written("#wiki", expects_reply="one")
        self.away()
        self.send("codex@h:b", "user", "Late", reply_to=question)
        self.assertEqual(self.remind(question, "codex@h:c").json, {"error": "not_delivered"})

    def test_what_is_not_a_question_of_the_user(self) -> None:
        information = self.written("#wiki")
        request = self.send("claude@h:a", "codex@h:b", expects_reply="one")
        for message in (information, request, 999):
            self.assertEqual(self.remind(message, "codex@h:b").json, {"error": "not_found"})
        for body in ({"message": "x"}, {"message": information, "sessions": "x"}):
            self.assertEqual(
                self.request("POST", "/web/remind", body, cookie=self.cookie).json, {"error": "bad_request"}
            )

    def test_only_the_signed_in_page_reminds(self) -> None:
        question = self.written("#wiki", expects_reply="one")
        body = {"message": question, "sessions": [self.key("codex@h:b")], "wake": []}
        self.assertEqual(self.request("POST", "/web/remind", body).status, 401)
        self.assertEqual(self.request("POST", "/web/remind", body, token="shared-token").status, 401)
        elsewhere = self.request("POST", "/web/remind", body, cookie=self.cookie, origin="http://evil.example")
        self.assertEqual(elsewhere.status, 403)
        self.assertEqual(self.execute("SELECT * FROM message_reminders"), [])


class DroppedTest(ReminderTestCase):
    def test_when_the_recipient_replies(self) -> None:
        question = self.written("#wiki", expects_reply="everyone")
        self.inbox("codex@h:b")
        self.reminded(question, "codex@h:b")
        self.send("codex@h:b", "user", "Mine", reply_to=question)
        self.assertEqual(self.inbox("codex@h:b"), [])

    def test_when_the_user_settles_the_question(self) -> None:
        question = self.written("#wiki", expects_reply="everyone")
        self.inbox("codex@h:b")
        self.reminded(question, "codex@h:b")
        self.db.settle(question)
        self.assertEqual(self.inbox("codex@h:b"), [])

    def test_when_the_question_is_archived(self) -> None:
        question = self.written("#wiki", expects_reply="everyone")
        self.inbox("codex@h:b")
        self.reminded(question, "codex@h:b")
        self.away()
        self.assertEqual(self.inbox("codex@h:b"), [])

    def test_with_its_session(self) -> None:
        question = self.written("#wiki", expects_reply="everyone")
        self.reminded(question, "codex@h:b")
        with self.db.transaction() as conn:
            topics.identify(conn, "codex@h:b", self.key("codex@h:b"), "new-key")
        self.assertEqual(self.execute("SELECT session_key FROM message_reminders"), [("new-key",)])


class AcknowledgedTest(ReminderTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.question = self.written("#wiki", expects_reply="everyone")
        self.inbox("codex@h:b")

    def test_by_the_hook_of_copilot(self) -> None:
        self.reminded(self.question, "codex@h:b")
        self.assertEqual(self.inbox("codex@h:b", mark_read=False), [(self.question, True)])
        self.bus.ack_messages("codex@h:b", [self.question])
        self.assertEqual(self.inbox("codex@h:b"), [])

    def test_after_a_codex_wake_up(self) -> None:
        self.reminded(self.question, "codex@h:b", wake=("codex@h:b",))
        (reminder,) = self.reminder_ids("codex@h:b")
        self.assertEqual(self.db.claim_reminders("codex@h:b", [reminder], ttl_seconds=86400)[1], [reminder])
        self.assertEqual(self.inbox("codex@h:b", mark_read=False), [])  # reserved for the queued turn
        self.assertEqual(self.db.mark_reserved_read("codex@h:b", [self.question]), 1)
        self.assertEqual(self.execute("SELECT * FROM message_reminders"), [])

    def test_only_for_its_session(self) -> None:
        self.inbox("codex@h:c")
        self.reminded(self.question, "codex@h:b", "codex@h:c")
        self.bus.ack_messages("codex@h:b", [self.question])
        self.assertEqual(self.inbox("codex@h:c"), [(self.question, True)])


class WakeTest(ReminderTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.question = self.written("#wiki", expects_reply="everyone")
        self.inbox("codex@h:b")

    def test_not_woken_unless_the_user_asks(self) -> None:
        self.reminded(self.question, "codex@h:b")
        self.assertEqual(self.pending(), [])
        self.reminded(self.question, "codex@h:b", wake=("codex@h:b",))
        self.assertEqual(self.pending(), [("codex@h:b", self.question, True)])

    def test_only_for_a_daemon_that_handles_reminders(self) -> None:
        self.reminded(self.question, "codex@h:b", wake=("codex@h:b",))
        self.assertEqual(self.pending(reminders=False), [])

    def test_two_daemons_claim_it_once(self) -> None:
        self.reminded(self.question, "codex@h:b", wake=("codex@h:b",))
        (reminder,) = self.reminder_ids("codex@h:b")
        self.assertEqual(self.db.claim_reminders("codex@h:b", [reminder])[1], [reminder])
        self.assertEqual(self.db.claim_reminders("codex@h:b", [reminder])[1], [])
        self.assertEqual(self.pending(), [])
        self.assertEqual(self.db.release_reminders("codex@h:b", [reminder]), 1)
        self.assertEqual(self.pending(), [("codex@h:b", self.question, True)])

    def test_a_reminder_replaces_the_wake_up_of_an_unread_question(self) -> None:
        unread = self.written("#wiki", expects_reply="one", wake=[self.key("codex@h:c")])
        self.assertEqual(self.pending(), [("codex@h:c", unread, False)])
        self.reminded(unread, "codex@h:c", wake=("codex@h:c",))
        self.assertEqual(self.pending(), [("codex@h:c", unread, True)])
        self.assertEqual(self.pending(reminders=False), [("codex@h:c", unread, False)])

    def test_the_preview_says_whether_a_wake_up_runs_in_the_background(self) -> None:
        self.add("claude@h:idle")
        question = self.written("claude@h:idle", expects_reply="one")
        preview = f"/web/recipients?remind={question}"
        self.assertFalse(self.request("GET", preview, cookie=self.cookie).json["background"])
        self.server.daemons.heard("h", "claude", self.clock(), reminders=True)
        self.assertTrue(self.request("GET", preview, cookie=self.cookie).json["background"])

    def test_the_preview_says_who_cannot_be_woken_by_a_reminder(self) -> None:
        self.add("copilot-vscode@h:v")
        question = self.written("copilot-vscode@h:v", expects_reply="one")
        self.assertEqual(self.concerned(question), {"copilot-vscode@h:v": "no_reminder_wake"})
        self.server.daemons._heard.clear()
        self.server.daemons.heard("h", "codex", self.clock())  # a daemon of an older version only
        self.assertEqual(self.concerned(self.question)["codex@h:b"], "no_reminder_wake")
        self.server.daemons.heard("h", "codex", self.clock(), reminders=True)
        self.assertEqual(self.concerned(self.question)["codex@h:b"], "")


class DaemonTest(ReminderTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.question = self.written("#wiki", expects_reply="everyone")
        self.inbox("codex@h:b")
        self.runs: list[str] = []
        self.codes = [1]

    def runner(self, cmd: list[str], cwd: str, timeout: int, extra_env: dict[str, str]) -> int:
        self.runs.append(cmd[-1] if "queue" not in cmd else cmd[cmd.index("--message") + 1])
        return self.codes.pop(0) if self.codes else 0

    def daemon(self) -> WakeDaemon:
        return WakeDaemon(
            client=self.bus, hostname="h", grace_seconds=0, max_retries=1, retry_backoff_seconds=0, runner=self.runner
        )

    def test_a_failure_then_a_new_attempt_for_a_daemon_that_had_given_up(self) -> None:
        unread = self.written("codex@h:c", expects_reply="one", wake=[self.key("codex@h:c")])
        daemon = self.daemon()
        self.assertEqual(daemon.poll_once(async_exec=False), 1)  # fails, and gives up: one attempt only
        self.assertEqual(daemon.poll_once(async_exec=False), 0)
        self.reminded(unread, "codex@h:c", wake=("codex@h:c",))
        self.assertEqual(daemon.poll_once(async_exec=False), 1)
        self.assertIn(f"- #{unread} from `user` [Reminder]", self.runs[-1])

    def test_the_queued_turn_confirms_it(self) -> None:
        self.codes = []
        self.reminded(self.question, "codex@h:b", wake=("codex@h:b",))
        self.assertEqual(self.daemon().poll_once(async_exec=False), 1)
        self.assertIn(f"- #{self.question} from `user` [Reminder]", self.runs[-1])
        self.assertEqual(self.db.fetch_wake_pending("h", grace_seconds=0, reminders=True), [])
        self.db.mark_reserved_read("codex@h:b", [self.question])
        self.assertEqual(self.execute("SELECT * FROM message_reminders"), [])


class ReviewTest(ReminderTestCase):
    def test_a_question_that_a_wake_up_holds_is_not_reminded(self) -> None:
        question = self.written("codex@h:c", expects_reply="one")
        self.assertEqual(self.db.claim_messages("codex@h:c", [question], ttl_seconds=86400)[1], [question])
        self.assertEqual(self.concerned(question), {})
        self.assertEqual(self.reminded(question, "codex@h:c", wake=("codex@h:c",)), 0)
        self.assertEqual(self.inbox("codex@h:c", mark_read=False), [])
        self.assertEqual(self.pending(), [])

    def test_a_reminder_made_before_the_wake_up_waits_for_its_end(self) -> None:
        question = self.written("codex@h:c", expects_reply="one")
        self.reminded(question, "codex@h:c")
        self.assertEqual(self.db.claim_messages("codex@h:c", [question], ttl_seconds=86400)[1], [question])
        self.assertEqual(self.inbox("codex@h:c", mark_read=False), [])

    def test_a_reminder_that_a_wake_up_holds_is_not_counted_again(self) -> None:
        question = self.written("#wiki", expects_reply="everyone")
        self.inbox("codex@h:b")
        self.reminded(question, "codex@h:b", wake=("codex@h:b",))
        (reminder,) = self.reminder_ids("codex@h:b")
        self.db.claim_reminders("codex@h:b", [reminder], ttl_seconds=86400)
        self.assertEqual(self.reminded(question, "codex@h:b"), 0)

    def test_a_reminder_of_nobody_does_not_start_the_limit(self) -> None:
        question = self.written("#wiki", expects_reply="one")
        self.assertEqual(self.remind(question, "nobody").json, {"reminded": 0})
        self.assertEqual(self.remind(question, "codex@h:b").json, {"reminded": 1})

    def test_an_older_daemon_on_the_same_machine_does_not_hide_the_newer_one(self) -> None:
        daemons, now = waking.Daemons(), 1000.0
        daemons.heard("h", "codex", now, reminders=True)
        daemons.heard("h", "codex", now + 1)
        self.assertTrue(daemons.alive("h", "codex", now + 2, reminders=True))
        self.assertFalse(daemons.alive("h", "codex", now + 2 + waking.DAEMON_SECONDS, reminders=True))
