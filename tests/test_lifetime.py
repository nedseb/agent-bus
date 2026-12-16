"""How long the bus delivers messages, what a reply or a wait changes, and what it erases."""

from __future__ import annotations

import contextlib
import io
import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from agent_bus import conversations, feed, lifetime, user_waits
from agent_bus.config import load_config
from agent_bus.db import AgentBusDB
from agent_bus.format import hints, missed_line, unread_lines
from agent_bus.hook import run_hook
from agent_bus.identity import short_hostname
from agent_bus.server import erase_regularly
from agent_bus.user import USER
from tests import test_topics
from tests.clock import Clock
from tests.sessions import SessionServer

A, B, C = "claude@h:aaaaaaaa", "claude@h:bbbbbbbb", "claude@h:cccccccc"
FRIDAY = time.time() - 5 * 86400
HOUR = 3600.0
DAY = 86400.0


class LifetimeTest(unittest.TestCase):
    """The clock starts on a Friday evening; `later` moves it."""

    @property
    def now(self) -> float:
        return self.clock()

    @now.setter
    def now(self, value: float) -> None:
        self.clock.advance(value - self.clock())

    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "bus.db"
        self.clock = Clock(FRIDAY)
        self.db = AgentBusDB(self.path, clock=self.clock)
        for name in (A, B, C):
            self.contact(name)
        self.now += 1

    def contact(self, name: str, **given: Any) -> None:
        self.db.touch_agent(name, "claude", "h", "wiki", {"session_id": name.rpartition(":")[2]}, **given)

    def later(self, hours: float, *alive: str) -> None:
        self.now += hours * HOUR
        for name in alive:
            self.contact(name)

    def send(self, sender: str, to: str, body: str = "x", **given: Any) -> int:
        self.now += 1
        return int(self.db.send_message(sender, to, body, **given)["id"])

    def inbox(self, name: str, **given: Any) -> list[int]:
        self.contact(name)
        return [m["id"] for m in self.db.fetch_inbox(name, **given)]

    def woken(self, name: str) -> list[int]:
        pending = self.db.fetch_wake_pending("h", grace_seconds=0.0)
        return [m["id"] for entry in pending if entry["agent"]["agent_id"] == name for m in entry["messages"]]

    def state(self, number: int) -> Any:
        with self.db.reading() as conn:
            return feed.state(conn, ("all", ""), number, 50, self.now)

    def group(self, number: int) -> str:
        found = self.state(number)["open"]
        return "archived" if found["archived"] else str(found["group"])


class ArchiveTest(LifetimeTest):
    def test_message_of_friday_is_not_delivered_on_monday(self) -> None:
        self.send(A, B)
        self.later(63)
        self.assertEqual(self.inbox(B), [])
        self.assertEqual(self.db.take_missed(B), {"": 1})
        self.assertEqual(self.db.take_missed(B), {}, "told once")

    def test_message_is_delivered_until_24_hours(self) -> None:
        number = self.send(A, B)
        self.later(23.9)
        self.assertEqual(self.db.take_missed(B), {})
        self.assertEqual(self.inbox(B), [number])

    def test_message_reserved_by_a_wake_that_failed_is_missed_once(self) -> None:
        number = self.send(A, B)
        self.db.claim_messages(B, [number])
        self.later(25)
        self.assertEqual(self.db.take_missed(B), {"": 1})
        self.assertEqual(self.db.take_missed(B), {})
        self.assertFalse(self.db.conversation(B, number)["messages"][0]["read"])

    def test_looking_at_what_was_missed_does_not_use_it(self) -> None:
        self.send(A, B)
        self.later(25)
        self.assertEqual(self.db.take_missed(B, keep=True), {"": 1})
        self.assertEqual(self.db.take_missed(B), {"": 1})

    def test_active_conversation_is_delivered_whole(self) -> None:
        first = self.send(A, B)
        self.later(20, A)
        second = self.send(A, B, reply_to=first)
        self.later(10)
        self.assertEqual(self.inbox(B), [first, second])

    def test_messages_to_groups_are_archived_too(self) -> None:
        self.send(A, "#wiki")
        self.send(A, "all")
        self.later(25)
        self.assertEqual(self.inbox(B), [])
        self.assertEqual(self.db.take_missed(B), {"": 1, "wiki": 1})

    def test_archived_message_wakes_nobody(self) -> None:
        number = self.send(A, B, wake=True)
        self.later(23, B)
        self.db.touch_agent(B, status="idle")
        self.now += 10
        self.assertEqual(self.woken(B), [number])
        self.later(2)
        self.assertEqual(self.woken(B), [])

    def test_limit_counts_only_what_is_delivered(self) -> None:
        for _ in range(3):
            self.send(A, B)
        self.later(25, A, B)
        number = self.send(A, B)
        self.assertEqual(self.inbox(B, limit=1), [number])


class WaitForUserTest(LifetimeTest):
    def ask(self) -> tuple[int, int]:
        request = self.send(A, B, expects_reply="one")
        self.inbox(B)
        return request, self.send(B, A, reply_to=request, awaiting_user=True)

    def test_approval_keeps_the_conversation_active(self) -> None:
        request, reply = self.ask()
        self.later(63)
        self.assertEqual(self.group(request), "approval")
        self.assertEqual(len(self.state(request)["awaited"]["approvals"]), 1)
        self.assertEqual(self.inbox(A), [reply])

    def test_hiding_the_approval_archives(self) -> None:
        request, reply = self.ask()
        self.later(63)
        with self.db.transaction() as conn:
            user_waits.hide(conn, None, reply)
        self.assertEqual(self.group(request), "archived")
        self.assertEqual(self.inbox(A), [])

    def test_answer_of_the_user_gives_a_day(self) -> None:
        """The hook says that the user wrote before it reads the messages: they must still be there."""
        request, _ = self.ask()
        more = self.send(A, B, reply_to=request)
        self.later(63)
        self.contact(B, user_wrote=0.0)
        self.assertEqual(self.inbox(B), [more])
        self.later(25)
        self.assertEqual(self.inbox(A), [])

    def test_closed_request_waits_for_nothing(self) -> None:
        request, _ = self.ask()
        self.later(63)
        self.db.close_request(request)
        self.assertEqual(self.inbox(A), [])

    def test_question_to_the_user(self) -> None:
        question = self.send(A, USER, expects_reply="one")
        self.later(63)
        self.assertEqual(self.group(question), "approval")
        answer = self.send(USER, A, reply_to=question)
        self.assertEqual(self.inbox(A), [answer])
        self.later(25)
        self.assertNotEqual(self.group(question), "approval")

    def test_wait_of_a_session_keeps_its_conversations(self) -> None:
        number = self.send(A, B)
        other = self.send(A, C)
        self.db.set_user_wait(B, "May I merge?")
        self.later(63)
        self.assertEqual(self.inbox(C), [], f"#{other} has nothing to do with the wait")
        self.assertEqual(self.inbox(B), [number])

    def test_wait_of_a_session_that_was_asked_with_its_topic(self) -> None:
        request = self.send(A, "#wiki", expects_reply="everyone")
        news = self.send(A, "#wiki")
        self.db.set_user_wait(B, "May I use the board?")
        self.later(63)
        self.assertEqual(self.inbox(B), [request], f"#{news} asked nothing")

    def test_wait_does_not_bring_back_older_conversations(self) -> None:
        self.send(A, B)
        self.later(25, A, B)
        self.db.set_user_wait(B, "May I merge?")
        self.assertEqual(self.inbox(B), [])

    def test_end_of_the_wait_gives_a_day(self) -> None:
        for end in ("user", "agent", "other question"):
            with self.subTest(end):
                number = self.send(A, B)
                self.db.set_user_wait(B, f"May I merge before: {end}?")
                self.later(63, A)
                if end == "user":
                    self.contact(B, user_wrote=0.0)
                else:
                    self.db.set_user_wait(B, "" if end == "agent" else "Which one?")
                self.assertEqual(self.inbox(B), [number])
                self.db.set_user_wait(B, "")

    def test_end_of_a_wait_says_nothing_of_another(self) -> None:
        _, reply = self.ask()
        self.db.set_user_wait(B, "May I merge?")
        self.later(63)
        self.db.set_user_wait(B, "")
        with self.db.transaction() as conn:
            user_waits.hide(conn, None, reply)
        self.assertEqual(self.inbox(A), [])

    def test_hidden_wait_archives(self) -> None:
        self.send(A, B)
        self.db.set_user_wait(B, "May I merge?")
        self.later(63)
        with self.db.transaction() as conn:
            user_waits.hide(conn, user_waits.shown(conn)[0]["id"], None)
        self.assertEqual(self.inbox(B), [])

    def test_wait_of_friday_is_still_counted_on_monday(self) -> None:
        self.db.set_user_wait(B, "May I merge?")
        self.later(63, A)
        state = self.state(0)
        self.assertEqual([w["question"] for w in state["awaited"]["waits"]], ["May I merge?"])
        self.assertTrue(state["waiting"])
        self.assertNotIn(B, [a["agent_id"] for a in self.db.list_agents()])


class ReplyTest(LifetimeTest):
    def test_reply_after_a_weekend(self) -> None:
        question = self.send(A, B)
        unread = self.send(B, A, reply_to=question)
        self.later(63, A, B)
        answer = self.send(B, A, reply_to=question)
        messages = self.db.fetch_inbox(A)
        self.assertEqual([m["id"] for m in messages], [answer])
        self.assertEqual(messages[0]["conversation"], question)
        self.assertEqual(messages[0]["earlier"], 2)
        self.assertIn(f"conversation_of={question}", "\n".join(hints(messages[0])))
        self.assertIn("2 earlier", "\n".join(hints(messages[0])))
        self.assertEqual([m["id"] for m in self.db.conversation(A, unread)["messages"]], [question, unread, answer])

    def test_reply_in_an_active_conversation_says_nothing_more(self) -> None:
        question = self.send(A, B)
        self.later(20, A, B)
        self.send(B, A, reply_to=question)
        message = self.db.fetch_inbox(A)[0]
        self.assertEqual(message["earlier"], 0)
        self.assertEqual(hints(message), [])

    def test_wake_says_that_there_are_earlier_messages(self) -> None:
        question = self.send(A, B)
        self.later(63, A, B)
        self.send(B, A, reply_to=question, wake=True)
        self.db.touch_agent(A, status="idle")
        self.now += 1
        (pending,) = self.db.fetch_wake_pending("h", grace_seconds=0.0)
        self.assertEqual(pending["messages"][0]["earlier"], 1)

    def test_reply_to_an_old_announcement(self) -> None:
        old = self.send(A, "all")
        self.later(60, A, B, C)
        reply = self.send(B, A, reply_to=old)
        self.assertEqual(self.inbox(A), [reply])
        self.assertEqual(self.inbox(C), [])

    def test_conversation_stays_active_after_the_reply(self) -> None:
        question = self.send(A, B)
        self.later(63, A, B)
        first = self.send(B, A, reply_to=question)
        self.later(20, A, B)
        second = self.send(B, A, reply_to=first)
        self.later(10)
        messages = self.db.fetch_inbox(A)
        self.assertEqual([(m["id"], m["earlier"]) for m in messages], [(first, 1), (second, 0)])


class HistoryTest(LifetimeTest):
    def test_archived_conversation(self) -> None:
        number = self.send(A, B)
        self.assertFalse(self.db.conversation(B, number)["archived"])
        self.later(63)
        found = self.db.conversation(B, number)
        self.assertEqual([m["id"] for m in found["messages"]], [number])
        self.assertTrue(found["archived"])

    def test_conversation_of_a_topic_that_was_not_received(self) -> None:
        number = self.send(A, "#wiki")
        direct = self.send(B, A, reply_to=number)
        self.later(63)
        self.contact("claude@h:dddddddd")
        found = self.db.conversation("claude@h:dddddddd", number)
        self.assertEqual([m["id"] for m in found["messages"]], [number, direct])

    def test_conversation_of_others(self) -> None:
        number = self.send(A, B)
        with self.assertRaisesRegex(ValueError, "not part"):
            self.db.conversation(C, number)

    def test_unknown_conversation(self) -> None:
        with self.assertRaisesRegex(ValueError, "#999"):
            self.db.conversation(A, 999)


class UnreadTest(LifetimeTest):
    """What the sender is told when a conversation is archived."""

    def told(self, name: str) -> list[int]:
        return [m["id"] for m in self.db.take_unread(name)]

    def test_direct_message_that_was_not_read(self) -> None:
        number = self.send(A, B, subject="Review")
        self.assertEqual(self.told(A), [])
        self.later(25)
        (message,) = self.db.take_unread(A, keep=True)
        self.assertIn(f"#{number}", unread_lines([message]))
        self.assertIn("not read", unread_lines([message]))
        self.assertEqual(self.told(A), [number])
        self.assertEqual(self.told(A), [])

    def test_read_message(self) -> None:
        self.send(A, B)
        self.inbox(B)
        self.later(25)
        self.assertEqual(self.told(A), [])

    def test_missed_message_is_not_read(self) -> None:
        number = self.send(A, B)
        self.later(25, B)
        self.db.take_missed(B)
        self.assertEqual(self.told(A), [number])

    def test_request_without_the_expected_replies(self) -> None:
        request = self.send(A, "#wiki", expects_reply="everyone")
        self.inbox(C)
        self.send(B, A, reply_to=request)
        self.later(25)
        (message,) = self.db.take_unread(A)
        self.assertIn("1 of 2", unread_lines([message]))
        self.assertEqual(self.group(request), "archived")
        self.assertEqual(self.state(request)["open"]["pending"], [])

    def test_answered_or_closed_request(self) -> None:
        request = self.send(A, B, expects_reply="one")
        self.send(B, A, reply_to=request)
        self.inbox(A)
        self.db.close_request(self.send(A, B, expects_reply="one"))
        self.later(25)
        self.assertEqual(self.told(A), [])

    def test_announcement_and_message_to_the_user(self) -> None:
        self.send(A, "#wiki")
        self.send(A, "all")
        self.send(A, USER)
        self.later(25)
        self.assertEqual(self.told(A), [])

    def test_reply_of_another_does_not_hide_the_unread_message(self) -> None:
        number = self.send(A, B)
        self.later(25, A, B, C)
        self.send(A, C, reply_to=number)
        self.assertEqual(self.told(A), [number])


class AbsentTest(LifetimeTest):
    def test_absent_session_is_not_listed(self) -> None:
        self.later(25, A)
        self.assertEqual([a["agent_id"] for a in self.db.list_agents()], [A])

    def test_new_conversation_is_refused(self) -> None:
        self.later(48, A)
        with self.assertRaisesRegex(ValueError, "last seen"):
            self.send(A, B)
        self.assertEqual(self.db.list_messages(), [])

    def test_unknown_reply_does_not_open_the_door(self) -> None:
        self.later(48, A)
        with self.assertRaises(ValueError):
            self.send(A, B, reply_to=999)

    def test_reply_is_accepted_and_waits_a_day(self) -> None:
        for hours, received in ((20, True), (30, False)):
            with self.subTest(hours):
                question = self.send(A, B)
                self.later(63, B)
                self.assertIn("absent", self.db.check_recipient_warning(A, B, question))
                answer = self.send(B, A, reply_to=question)
                self.later(hours)
                self.assertEqual(self.inbox(A), [answer] if received else [])

    def test_the_user_can_write(self) -> None:
        self.later(48)
        number = self.send(USER, B)
        self.assertEqual(self.inbox(B), [number])

    def test_back_after_three_days(self) -> None:
        self.db.join_topic(B, "review", create=True)
        self.db.join_topic(A, "review")
        self.later(30, A)
        self.send(A, "#review")
        self.later(42)
        self.assertEqual(self.inbox(B), [])
        self.assertEqual(self.db.take_missed(B), {"review": 1})
        self.assertIn(B, [a["agent_id"] for a in self.db.list_agents()])
        (agent,) = [a for a in self.db.list_agents() if a["agent_id"] == B]
        self.assertEqual(agent["topics"], ["review"])


class EraseTest(LifetimeTest):
    def erase(self, days: float = 30) -> None:
        self.db.erase(days)

    def count(self, table: str) -> int:
        with self.db.reading() as conn:
            return int(conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])

    def test_old_conversation(self) -> None:
        number = self.send(A, "#wiki", expects_reply="one")
        self.inbox(B)
        self.send(B, A, reply_to=number, awaiting_user=True)
        self.send(USER, A, reply_to=number)
        self.db.record_wake_note(B, [{"id": number, "from_agent": A}], self.now)
        self.later(29 * 24, B)
        self.erase()
        self.assertEqual(self.count("messages"), 3)
        self.later(2 * 24)
        self.erase()
        for table in ("messages", "message_reads", "message_recipients", "conversations", "user_seen", "wake_notes"):
            self.assertEqual(self.count(table), 0, table)

    def test_reply_too_late(self) -> None:
        number = self.send(A, B)
        self.later(31 * 24, A, B)
        self.erase()
        with self.assertRaisesRegex(ValueError, "erased"):
            self.send(B, A, reply_to=number)
        with self.assertRaisesRegex(ValueError, "erased"):
            self.db.conversation(A, number)

    def test_long_conversation_is_complete(self) -> None:
        first = self.send(A, B)
        last = first
        for _ in range(4):
            self.later(10 * 24, A, B)
            last = self.send(A, B, reply_to=last)
        self.later(24, A, B)
        self.erase()
        self.assertEqual(len(self.db.conversation(A, first)["messages"]), 5)

    def test_forgotten_session(self) -> None:
        self.db.touch_agent(B, title="Login")
        self.db.join_topic(B, "review", create=True)
        self.db.set_user_wait(B, "May I merge?")
        self.later(60 * 24, A)
        self.erase()
        self.assertEqual(self.count("agents"), 1)
        for table in ("session_titles", "user_waits", "missed_notices"):
            self.assertEqual(self.count(table), 0, table)
        self.contact(B)
        (agent,) = [a for a in self.db.list_agents() if a["agent_id"] == B]
        self.assertEqual(agent["topics"], ["wiki"])

    def test_old_wait_of_a_session_still_there(self) -> None:
        self.db.set_user_wait(B, "May I merge?")
        self.later(31 * 24, B)
        self.erase()
        self.assertEqual(self.count("user_waits"), 0)
        self.assertEqual(self.count("agents"), 1)

    def test_conversation_that_the_user_just_answered(self) -> None:
        request = self.send(A, B, expects_reply="one")
        self.send(B, A, reply_to=request, awaiting_user=True)
        self.later(29.8 * 24, A)
        self.contact(B, user_wrote=0.0)
        self.later(6)
        self.erase()
        self.assertEqual(self.group(request), "running")
        self.later(31 * 24)
        self.erase()
        self.assertEqual(self.count("messages"), 0)

    def test_session_of_a_conversation_that_remains(self) -> None:
        self.db.touch_agent(B, title="Login")
        question = self.send(B, A)
        self.later(29 * 24, A)
        last = self.send(A, B, reply_to=question)
        self.later(3 * 24, A)
        self.erase()
        self.send(A, B, reply_to=last)
        self.assertEqual(self.state(question)["agents"][B]["title"], "Login")
        self.assertNotIn(C, self.state(question)["agents"])

    def test_another_duration_or_everything(self) -> None:
        self.send(A, B)
        self.later(40 * 24)
        self.erase(0)
        self.erase(60)
        self.assertEqual(self.count("messages"), 1)
        self.assertEqual(self.inbox(B), [], "archived all the same")
        self.erase(7)
        self.assertEqual(self.count("messages"), 0)


class UpdateTest(LifetimeTest):
    """The first start of this version on an existing database."""

    def reopen(self) -> None:
        with sqlite3.connect(self.path) as conn:
            conn.execute("DELETE FROM conversations")
            conn.execute("UPDATE messages SET conversation = 0, told = 0")
        conn.close()
        self.db = AgentBusDB(self.path, clock=self.clock)

    def test_messages_get_their_conversation(self) -> None:
        first = self.send(A, B)
        other = self.send(A, C)
        reply = self.send(B, A, reply_to=first)
        last = self.send(A, B, reply_to=reply)
        self.later(20)
        self.reopen()
        with self.db.reading() as conn:
            found = {c.id: [m["id"] for m in c.messages] for c in conversations.every(conn, self.now)}
            self.assertEqual(lifetime.active(conn, self.now), {first, other})
        self.assertEqual(found, {first: [first, reply, last], other: [other]})
        self.assertEqual(self.inbox(B), [first, last])

    def test_senders_are_not_told_of_the_past(self) -> None:
        self.send(A, B)
        self.later(25, A)
        self.reopen()
        self.assertEqual(self.db.take_unread(A), [])

    def test_second_start_changes_nothing(self) -> None:
        number = self.send(A, B)
        self.later(25)
        self.db = AgentBusDB(self.path, clock=self.clock)
        self.assertEqual([m["id"] for m in self.db.take_unread(A)], [number])


class ChannelTest(test_topics.TopicServerTestCase):
    """What agents see through their tools, their hooks and their watcher."""

    def setUp(self) -> None:
        super().setUp()
        self.a = SessionServer("claude", "aaaaaaaa", self.config)
        self.b = SessionServer("claude", "bbbbbbbb", self.config)
        self.call(self.a, "bus_register")
        self.call(self.b, "bus_register")
        self.number = int(self.db.send_message(self.address("a"), self.address("b"), "Review?")["id"])

    @staticmethod
    def call(server: SessionServer, tool: str, **arguments: Any) -> str:
        params = {"name": tool, "arguments": arguments}
        response = server.handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params})
        assert response is not None
        return str(response["result"]["content"][0]["text"])

    def address(self, letter: str) -> str:
        return f"claude@{short_hostname()}:{letter * 8}"

    def age(self, hours: float) -> None:
        with self.db.transaction() as conn:
            conn.execute("UPDATE conversations SET last_at = last_at - ?", (hours * HOUR,))

    def hook(self, letter: str) -> str:
        out = run_hook(
            {"session_id": letter * 8, "hook_event_name": "UserPromptSubmit", "cwd": str(self.base)},
            client_type="claude",
            config_path=str(self.config),
        )
        return str(out.get("hookSpecificOutput", {}).get("additionalContext", ""))

    def test_the_hook_tells_both_once(self) -> None:
        self.age(25)
        self.assertIn("You missed 1 message(s) sent to you", self.hook("b"))
        self.assertIn(f"your message #{self.number} to `{self.address('b')}` was not read", self.hook("a"))
        self.assertEqual((self.hook("a"), self.hook("b")), ("", ""))

    def test_the_watcher_is_not_woken_for_a_message_that_was_not_read(self) -> None:
        self.age(25)
        self.assertNotIn("unread", self.bus.watch_messages(self.address("a")))
        self.assertIn("was not read", self.call(self.a, "bus_check_inbox"))
        self.assertNotIn("was not read", self.call(self.a, "bus_check_inbox"))

    def test_looking_at_the_inbox_keeps_the_notice(self) -> None:
        self.age(25)
        for mark_read in (False, False, True):
            self.assertIn("was not read", self.call(self.a, "bus_check_inbox", mark_read=mark_read))

    def test_notices_received_while_waiting_are_all_shown(self) -> None:
        inboxes: list[dict[str, Any]] = [{"missed": {"": 1}}, {"missed": {"wiki": 2}}, {"messages": []}]
        with (
            mock.patch.object(self.a, "_read_messages", side_effect=inboxes),
            mock.patch("agent_bus.mcp_server.time.sleep"),
            mock.patch("agent_bus.mcp_server.time.monotonic", side_effect=[0.0, 1.0, 2.0, 99.0]),
        ):
            text = self.call(self.a, "bus_wait_for_message")
        self.assertIn("missed 1", text)
        self.assertIn("missed 2", text)

    def test_history_of_a_conversation(self) -> None:
        self.assertIn("1 message(s).", self.call(self.b, "bus_history", conversation_of=self.number))
        self.age(25)
        text = self.call(self.b, "bus_history", conversation_of=self.number)
        self.assertIn("archived: a reply makes it active", text)
        self.assertIn("Review?", text)
        self.assertIn("[unread] [archived]", self.call(self.b, "bus_history"))

    def test_reply_to_an_archived_conversation(self) -> None:
        self.age(25)
        self.call(self.b, "bus_send_message", to=self.address("a"), body="Done", reply_to=self.number)
        self.assertIn(f"conversation_of={self.number}", self.hook("a"))

    def test_refusals_say_why(self) -> None:
        with self.db.transaction() as conn:
            conn.execute("UPDATE agents SET last_seen = last_seen - ? WHERE agent_id = ?", (2 * DAY, self.address("b")))
        self.assertIn("absent, last seen on", self.call(self.a, "bus_send_message", to=self.address("b"), body="x"))
        self.age(31 * 24)
        self.db.erase(30)
        answer = self.call(self.a, "bus_send_message", to="all", body="x", reply_to=self.number)
        self.assertIn("was erased", answer)
        self.assertIn("was erased", self.call(self.a, "bus_history", conversation_of=self.number))


class EraseRegularlyTest(LifetimeTest):
    def test_it_erases_at_start_and_again(self) -> None:
        stop = mock.Mock()
        stop.wait.side_effect = [False, True]
        db = mock.Mock()
        db.erase.side_effect = [sqlite3.OperationalError("database is locked"), None]
        with contextlib.redirect_stderr(io.StringIO()) as errors:
            erase_regularly(db, 30.0, stop)
        self.assertEqual(db.erase.mock_calls, [mock.call(30.0)] * 2)
        self.assertIn("locked", errors.getvalue())

    def test_history_days(self) -> None:
        config = self.path.with_name("config.json")
        for value, expected in (("30", 0.0), (7, 7.0), (0, 0.0), (-1, 0.0), (True, 0.0), (None, 0.0), (0.5, 0.5)):
            with self.subTest(value=value), contextlib.redirect_stderr(io.StringIO()):
                config.write_text(json.dumps({"history_days": value}))
                self.assertEqual(load_config(config)["history_days"], expected)
        config.write_text("{}")
        self.assertEqual(load_config(config)["history_days"], 30.0)


class TextTest(unittest.TestCase):
    def test_missed_messages(self) -> None:
        self.assertIn('topic="wiki"', missed_line({"wiki": 2}))
        self.assertIn("2 message(s) sent to you", missed_line({"": 2}))


if __name__ == "__main__":
    unittest.main()
