"""Tests for what the web page shows: conversations, their groups, tabs, and what the user has seen."""

from __future__ import annotations

import sqlite3
import time
import unittest
from typing import Any
from urllib.parse import quote

from tests import test_web
from tests.sessions import session_id

DAY = 86400.0
HOUR = 3600.0


class ConversationTestCase(test_web.WebTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.session("claude@h:a", "sa", task="docs")
        self.session("codex@h:b", "sb", repo="wiki", status="idle")
        self.cookie = self.sign_in()

    def send(self, sender: str, target: str, body: str = "x", **fields: Any) -> int:
        return int(self.db.send_message(sender, target, body, **fields)["id"])

    def ask(self, sender: str = "claude@h:a", target: str = "codex@h:b", **fields: Any) -> int:
        return self.send(sender, target, **{"expects_reply": "one", **fields})

    def show(self, view: str = "all", **fields: Any) -> dict[str, Any]:
        query = "".join(f"&{name}={value}" for name, value in fields.items())
        return self.state(self.cookie, f"{quote(view)}{query}")

    def groups(self, view: str = "all") -> dict[str, list[int]]:
        found: dict[str, list[int]] = {}
        for conversation in self.show(view)["conversations"]:
            found.setdefault(conversation["group"], []).append(conversation["id"])
        return found

    def ids(self, view: str = "all") -> list[int]:
        return [c["id"] for c in self.show(view)["conversations"]]

    def one(self, view: str = "all") -> dict[str, Any]:
        (conversation,) = self.show(view)["conversations"]
        assert isinstance(conversation, dict)
        return conversation


class ConversationsTest(ConversationTestCase):
    def test_a_question_and_its_replies_are_one_conversation(self) -> None:
        question = self.send("claude@h:a", "codex@h:b", subject="Login page")
        reply = self.send("codex@h:b", "claude@h:a", reply_to=question)
        last = self.send("claude@h:a", "codex@h:b", reply_to=reply)
        other = self.send("codex@h:b", "claude@h:a", subject="Another")
        self.assertEqual(self.ids(), [other, question])
        found = self.show(open=question)["open"]
        self.assertEqual([m["id"] for m in found["messages"]], [question, reply, last])
        summary = self.show()["conversations"][1]
        self.assertEqual((summary["title"], summary["count"]), ("Login page", 3))
        self.assertEqual(summary["people"], ["claude@h:a", "codex@h:b"])
        self.assertEqual(summary["at"], self.execute("SELECT created_at FROM messages WHERE id = ?", last)[0][0])

    def test_a_reply_to_an_unknown_message_starts_a_conversation(self) -> None:
        first = self.send("claude@h:a", "codex@h:b")
        orphan = self.send("codex@h:b", "claude@h:a", reply_to=first)
        follow = self.send("claude@h:a", "codex@h:b", reply_to=orphan)
        self.execute("DELETE FROM messages WHERE id = ?", first)
        self.assertEqual(self.ids(), [orphan])
        self.assertEqual([m["id"] for m in self.show(open=orphan)["open"]["messages"]], [orphan, follow])

    def test_the_title_is_the_first_subject_or_the_first_line(self) -> None:
        question = self.send("claude@h:a", "codex@h:b", "\n  First line  \nsecond")
        self.assertEqual((self.one()["title"], self.one()["last_subject"]), ("First line", ""))
        self.send("codex@h:b", "claude@h:a", reply_to=question, subject="Re: First line")
        self.assertEqual(self.one()["last_subject"], "")
        self.send("codex@h:b", "claude@h:a", reply_to=question, subject="The installer")
        self.assertEqual((self.one()["title"], self.one()["last_subject"]), ("First line", "The installer"))
        self.send("codex@h:b", "claude@h:a", reply_to=question, subject="  ")
        self.send("codex@h:b", "claude@h:a", reply_to=question)  # says nothing about its subject
        self.assertEqual(self.one()["last_subject"], "The installer")

    def test_a_long_first_line_is_cut(self) -> None:
        self.send("claude@h:a", "codex@h:b", "word " * 1000)
        self.assertLessEqual(len(self.one()["title"]), 200)

    def test_a_message_to_a_group_says_so(self) -> None:
        self.send("claude@h:a", "#wiki")
        self.assertEqual((self.one()["to"], self.one()["people"]), ("#wiki", ["claude@h:a"]))
        self.execute("DELETE FROM messages")
        self.send("claude@h:a", "codex@h:b")
        self.assertEqual(self.one()["to"], "")


class GroupsTest(ConversationTestCase):
    def test_what_waits_for_the_user_comes_first(self) -> None:
        running = self.ask()
        late = self.ask()
        early = self.ask()
        news = self.send("claude@h:a", "codex@h:b")
        answered = self.ask()
        self.send("codex@h:b", "claude@h:a", reply_to=answered)
        closed = self.ask()
        self.db.close_request(closed)
        for request, hours in ((early, 2), (late, 1)):
            self.send("codex@h:b", "claude@h:a", reply_to=request, awaiting_user=True)
            self.away(hours=hours)
        self.assertEqual(
            self.groups(), {"approval": [early, late], "running": [running], "recent": [closed, answered, news]}
        )

    def test_an_approval_gives_the_reply_to_hide_and_its_author(self) -> None:
        request = self.ask()
        hold = self.send("codex@h:b", "claude@h:a", reply_to=request, awaiting_user=True)
        at = self.execute("SELECT created_at FROM messages WHERE id = ?", hold)[0][0]
        expected = {"request": request, "reply": hold, "agent": "codex@h:b", "at": at}
        self.assertEqual(self.one()["approvals"], [expected])
        self.assertEqual(self.show()["awaited"]["approvals"], [expected | {"conversation": request}])
        self.request("POST", "/web/hide", {"reply": hold}, cookie=self.cookie)
        self.assertEqual((self.one()["group"], self.one()["approvals"]), ("running", []))

    def test_the_oldest_approval_of_a_conversation_comes_first(self) -> None:
        self.session("claude@h:c", "sc", repo="wiki")
        request = self.ask(target="#wiki", expects_reply="everyone")
        late = self.send("claude@h:c", "claude@h:a", reply_to=request, awaiting_user=True)
        early = self.send("codex@h:b", "claude@h:a", reply_to=request, awaiting_user=True)
        # The only date moved in SQL: a reply older than the one sent before it shows that the order is by time, and
        # a clock that only moves forward cannot give it
        self.execute("UPDATE messages SET created_at = created_at - ? WHERE id = ?", HOUR, early)
        self.assertEqual([a["reply"] for a in self.one()["approvals"]], [early, late])

    def test_a_request_inside_a_conversation_counts_for_it(self) -> None:
        first = self.send("claude@h:a", "codex@h:b")
        request = self.ask("codex@h:b", "claude@h:a", reply_to=first)
        conversation = self.one()
        self.assertEqual((conversation["id"], conversation["group"]), (first, "running"))
        self.assertEqual([p["request"] for p in conversation["pending"]], [request])

    def test_missing_replies(self) -> None:
        self.session("claude@h:c", "sc", repo="wiki")
        self.session("claude@h:d", "sd", repo="wiki")
        request = self.ask(target="#wiki", expects_reply="everyone")
        self.send("codex@h:b", "claude@h:a", reply_to=request)
        self.send("claude@h:c", "claude@h:a", reply_to=request, awaiting_user=True)
        self.db.fetch_inbox("claude@h:d")  # reading is not replying
        self.assertEqual(
            self.one()["pending"],
            [
                {
                    "request": request,
                    "to": "#wiki",
                    "expects_reply": "everyone",
                    "answered": 1,
                    "total": 3,
                    "missing": ["claude@h:d"],
                    "waits_for": "everyone",
                }
            ],
        )

    def test_who_a_waiting_request_waits_for(self) -> None:
        cases = [
            ("codex@h:b", "user", "one", "user"),
            ("claude@h:a", "#wiki", "one", "anyone"),
            ("claude@h:a", "all", "one", "anyone"),
            ("claude@h:a", "#wiki", "everyone", "everyone"),
            ("claude@h:a", "codex@h:b", "one", "recipient"),
        ]
        for sender, target, expects, waits_for in cases:
            with self.subTest(target=target, expects=expects):
                request = self.ask(sender, target, expects_reply=expects)
                (found,) = [c for c in self.show()["conversations"] if c["id"] == request]
                self.assertEqual([p["waits_for"] for p in found["pending"]], [waits_for])

    def test_everyone_is_one_for_a_single_recipient(self) -> None:
        for target in ("codex@h:b", "user"):
            with self.subTest(target=target):
                self.assertEqual(
                    self.db.send_message("claude@h:a", target, "x", expects_reply="everyone")["expects_reply"], "one"
                )

    def test_a_late_reply_brings_its_conversation_up(self) -> None:
        old = self.send("claude@h:a", "codex@h:b")
        self.away(hours=29)
        recent = self.send("claude@h:a", "codex@h:b")
        self.away(hours=1)
        self.assertEqual(self.groups(), {"recent": [recent, old]})
        self.send("codex@h:b", "claude@h:a", reply_to=old)
        self.assertEqual(self.ids(), [old, recent])

    def test_archived_requests_no_longer_wait_and_stay_open(self) -> None:
        old = self.ask()
        self.away()
        state = self.show()
        self.assertEqual([(c["group"], c["archived"]) for c in state["conversations"]], [("recent", True)])
        self.assertEqual(state["conversations"][0]["pending"], [])
        self.assertEqual(self.execute("SELECT closed_at FROM messages WHERE id = ?", old), [(None,)])

    def test_an_old_request_of_an_active_conversation_still_waits(self) -> None:
        old = self.ask()
        reply = self.send("claude@h:a", "codex@h:b", reply_to=old)
        self.away()
        self.send("claude@h:a", "codex@h:b", reply_to=reply)
        self.assertEqual((self.one()["group"], [p["request"] for p in self.one()["pending"]]), ("running", [old]))

    def test_only_the_last_finished_conversations_are_sent(self) -> None:
        request = self.ask()
        sent = [self.send("claude@h:a", "codex@h:b") for _ in range(55)]
        state = self.show()
        self.assertEqual([c["id"] for c in state["conversations"]], [request, *sent[:4:-1]])
        self.assertTrue(state["more"])
        state = self.show(limit=100)
        self.assertEqual([c["id"] for c in state["conversations"]], [request, *sent[::-1]])
        self.assertFalse(state["more"])


class ArchivedTest(ConversationTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.old = self.send("claude@h:a", "codex@h:b")
        self.ask_user = self.ask("claude@h:a", "user")
        self.away()
        self.new = self.send("claude@h:a", "codex@h:b")

    def test_archived_conversations_keep_their_place(self) -> None:
        state = self.show()
        found = [(c["id"], c["archived"]) for c in state["conversations"]]
        self.assertEqual(found, [(self.ask_user, False), (self.new, False), (self.old, True)])
        self.assertEqual(state["archived"], 1)

    def test_hidden(self) -> None:
        state = self.show(archived=0, open=self.old)
        self.assertEqual([c["id"] for c in state["conversations"]], [self.ask_user, self.new])
        self.assertEqual((state["archived"], state["open"]["id"]), (1, self.old))
        self.assertEqual(self.show("topic:wiki", archived=0)["archived"], 0)

    def test_hidden_ones_do_not_count_as_older_conversations(self) -> None:
        state = self.show(archived=0, limit=1)
        self.assertEqual(([c["id"] for c in state["conversations"]][1:], state["more"]), ([self.new], False))
        self.assertTrue(self.show(limit=1)["more"])

    def test_hidden_ones_are_neither_new_nor_marked_as_seen(self) -> None:
        self.assertEqual([self.show()["unseen"], self.show(archived=0)["unseen"]], [3, 2])
        body = {"view": "all", "last": self.new, "archived": False}
        self.assertEqual(self.request("POST", "/web/seen", body, cookie=self.cookie).status, 200)
        self.assertEqual([self.show()["unseen"], self.show(archived=0)["unseen"]], [1, 0])

    def test_reply_of_the_user_makes_it_active(self) -> None:
        body = {"to": "codex@h:b", "body": "Again", "reply_to": self.old}
        self.assertEqual(self.request("POST", "/web/send", body, cookie=self.cookie).status, 200)
        self.assertEqual(self.show()["archived"], 0)

    def undelivered(self, number: int) -> list[bool]:
        return [m["undelivered"] for m in self.show(open=number)["open"]["messages"]]

    def test_message_that_nobody_read(self) -> None:
        self.assertEqual(self.undelivered(self.old), [True])
        self.assertEqual(self.undelivered(self.new), [False], "it can still be delivered")
        self.assertEqual(self.undelivered(self.ask_user), [False])
        self.send("user", "codex@h:b", reply_to=self.old)
        self.assertEqual(self.undelivered(self.old), [True, False], "only the reply is delivered")

    def test_message_that_somebody_read(self) -> None:
        self.session("codex@h:d", repo="wiki")
        group = self.send("claude@h:a", "#wiki")
        self.db.fetch_inbox("codex@h:d")
        self.away()
        self.assertEqual(self.undelivered(group), [False])

    def test_old_message_to_the_user(self) -> None:
        told = self.send("claude@h:a", "user")
        self.away()
        self.assertEqual(self.undelivered(told), [False], "the page shows it to them")


class TabsTest(ConversationTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.session("antigravity@h:c", "sc", repo="")  # follows no topic

    def tabs(self) -> dict[str, tuple[int, bool]]:
        state = self.show()
        tabs = {t["name"]: (t["unseen"], t["waiting"]) for t in state["topics"]}
        return tabs | {"": (state["unseen"], state["waiting"])}

    def test_a_topic_shows_its_conversations(self) -> None:
        wiki = self.send("claude@h:a", "#wiki")
        reply = self.send("codex@h:b", "claude@h:a", reply_to=wiki)
        everyone = self.send("claude@h:a", "all")
        self.assertEqual(self.ids(), [everyone, wiki])
        self.assertEqual((self.ids("topic:wiki"), self.ids("topic:steamicc")), ([wiki], []))
        self.assertEqual(self.tabs(), {"steamicc": (0, False), "wiki": (2, False), "": (3, False)})
        self.assertEqual(reply, wiki + 1)

    def test_a_conversation_without_a_topic_is_under_the_only_one_of_its_sender(self) -> None:
        message = self.send("claude@h:a", "codex@h:b")
        self.assertEqual(self.execute("SELECT topic FROM messages"), [("",)])
        self.assertEqual((self.ids("topic:steamicc"), self.one()["topic"]), ([message], "steamicc"))
        self.db.join_topic("claude@h:a", "wiki")  # leaves the topic of its folder
        self.assertEqual(self.one()["topic"], "wiki")
        self.db.join_topic("claude@h:a", "steamicc")
        self.assertEqual(self.one()["topic"], "")
        self.assertEqual(self.execute("SELECT topic FROM messages"), [("",)])

    def test_a_message_to_everyone_or_from_a_session_without_topic_has_none(self) -> None:
        self.send("claude@h:a", "all")
        self.send("antigravity@h:c", "claude@h:a")
        self.assertEqual([c["topic"] for c in self.show()["conversations"]], ["", ""])

    def test_a_tab_is_marked_when_something_waits_for_the_user(self) -> None:
        request = self.ask()
        self.send("codex@h:b", "claude@h:a", reply_to=request, awaiting_user=True)
        self.assertEqual({k: v[1] for k, v in self.tabs().items()}, {"steamicc": True, "wiki": False, "": True})

    def test_a_reported_wait_marks_the_topics_of_its_session(self) -> None:
        self.db.set_user_wait("codex@h:b", "Merge?")
        self.assertEqual(self.show()["awaited"]["waits"][0]["topics"], ["wiki"])
        self.assertEqual({k: v[1] for k, v in self.tabs().items()}, {"steamicc": False, "wiki": True, "": True})
        self.away()
        self.assertEqual({k: v[1] for k, v in self.tabs().items()}, {"steamicc": False, "wiki": True, "": True})

    def test_a_reported_wait_gives_the_last_conversations_of_its_session(self) -> None:
        self.send("claude@h:a", "antigravity@h:c")
        sent = [self.send("codex@h:b", "claude@h:a", subject=f"Subject {i}") for i in range(7)]
        self.db.set_user_wait("codex@h:b", "Merge?")
        found = self.show()["awaited"]["waits"][0]["conversations"]
        self.assertEqual([c["id"] for c in found], sent[:1:-1])
        self.assertEqual((found[0]["title"], found[0]["at"] > 0), ("Subject 6", True))

    def test_a_session_shows_what_it_sent_and_what_it_received(self) -> None:
        wrote = self.send("codex@h:b", "#steamicc")
        received = self.send("antigravity@h:c", "codex@h:b")
        asked = self.ask("claude@h:a", "#wiki")
        news = self.send("claude@h:a", "#wiki")
        everyone = self.send("claude@h:a", "all")
        self.send("claude@h:a", "antigravity@h:c")
        both = self.send("claude@h:a", "codex@h:b")
        self.send("codex@h:b", "claude@h:a", reply_to=both)
        key = session_id("codex@h:b")
        self.assertEqual(sorted(self.ids(f"session:{key}")), [wrote, received, asked, news, everyone, both])
        self.assertEqual(sorted(self.ids(f"sent:{key}")), [wrote, both])
        self.assertEqual(sorted(self.ids(f"received:{key}")), [received, asked, news, everyone, both])
        self.assertEqual(self.ids("session:nobody"), [])

    def test_announcements_do_not_explain_a_reported_wait(self) -> None:
        asked = self.ask("claude@h:a", "#wiki")
        self.send("claude@h:a", "#wiki")
        self.db.set_user_wait("codex@h:b", "Merge?")
        self.assertEqual([c["id"] for c in self.show()["awaited"]["waits"][0]["conversations"]], [asked])

    def test_refused_views(self) -> None:
        for view, status, error in (
            ("topic:nothing", 404, "unknown_topic"),
            ("topic:", 400, "bad_request"),
            ("session:", 400, "bad_request"),
            ("sent:", 400, "bad_request"),
            ("all&archived=x", 400, "bad_request"),
            ("waiting", 400, "bad_request"),
            ("all&open=x", 400, "bad_request"),
            ("all&limit=x", 400, "bad_request"),
        ):
            reply = self.request("GET", f"/web/state?view={view}", cookie=self.cookie)
            self.assertEqual((reply.status, reply.json["error"]), (status, error), view)


class OpenConversationTest(ConversationTestCase):
    def test_any_message_opens_its_conversation_in_any_tab(self) -> None:
        question = self.send("claude@h:a", "codex@h:b", "why?", subject="Q")
        reply = self.send("codex@h:b", "claude@h:a", "because", reply_to=question)
        found = self.show("topic:wiki", open=reply)["open"]
        self.assertEqual((found["id"], found["title"]), (question, "Q"))
        message = found["messages"][1]
        self.assertEqual((message["from"], message["to"], message["body"]), ("codex@h:b", "claude@h:a", "because"))
        self.assertEqual(
            (message["seen"], message["awaiting_user"], message["status"]["state"]), (False, False, "unread")
        )

    def test_an_unknown_number_opens_nothing(self) -> None:
        self.assertIsNone(self.show(open=999)["open"])
        self.assertIsNone(self.show()["open"])


class SeenTest(ConversationTestCase):
    def seen(self, view: str, last: object, cookie: str = "") -> int:
        return self.request("POST", "/web/seen", {"view": view, "last": last}, cookie=cookie or self.cookie).status

    def unseen(self, cookie: str = "") -> dict[int, int]:
        return {c["id"]: c["unseen"] for c in self.state(cookie or self.cookie)["conversations"]}

    def test_opening_a_conversation_marks_it_everywhere(self) -> None:
        first = self.send("claude@h:a", "codex@h:b")
        reply = self.send("codex@h:b", "claude@h:a", reply_to=first)
        other = self.send("claude@h:a", "codex@h:b")
        second_browser = self.sign_in()
        self.assertEqual(self.unseen(), {first: 2, other: 1})
        self.show(open=first)  # asking for it is not seeing it: the tab may be hidden
        self.assertEqual(self.unseen(), {first: 2, other: 1})
        self.assertEqual(self.seen(f"conversation:{first}", reply), 200)
        self.assertEqual(self.unseen(), {first: 0, other: 1})
        self.assertEqual(self.unseen(second_browser), {first: 0, other: 1})
        self.assertTrue(all(m["seen"] for m in self.show(open=first)["open"]["messages"]))
        self.assertEqual(len(self.db.fetch_inbox("codex@h:b")), 2)  # nothing was read for the recipient

    def test_a_message_that_the_page_has_not_shown_stays_new(self) -> None:
        first = self.send("claude@h:a", "codex@h:b")
        self.send("codex@h:b", "claude@h:a", reply_to=first)
        self.seen(f"conversation:{first}", first)
        self.assertEqual(self.unseen(), {first: 1})
        self.seen("all", first)
        self.assertEqual(self.unseen(), {first: 1})

    def test_a_tab_is_marked_at_once(self) -> None:
        wiki = self.send("claude@h:a", "#wiki")
        late = self.send("codex@h:b", "claude@h:a", reply_to=wiki)
        direct = self.send("claude@h:a", "codex@h:b")
        self.assertEqual(self.show()["last"], direct)
        self.assertEqual(self.seen("topic:wiki", direct), 200)
        self.assertEqual(self.unseen(), {wiki: 0, direct: 1})
        self.assertEqual(self.seen(f"session:{session_id('claude@h:a')}", direct), 200)
        self.assertEqual(self.unseen(), {wiki: 0, direct: 0})
        new = self.send("claude@h:a", "all")
        self.assertEqual(self.seen("all", new), 200)
        self.assertEqual(self.show()["unseen"], 0)
        self.assertEqual(late, wiki + 1)

    def test_refused(self) -> None:
        for body in ({"view": "all"}, {"view": "all", "last": "x"}, {"last": 1}, {"view": "conversation:x", "last": 1}):
            reply = self.request("POST", "/web/seen", body, cookie=self.cookie)
            self.assertEqual((reply.status, reply.json["error"]), (400, "bad_request"), body)
        self.assertEqual(self.request("POST", "/web/seen", {"view": "all", "last": 1}).status, 401)


class SessionsTest(ConversationTestCase):
    def sessions(self) -> dict[str, dict[str, Any]]:
        return {s["id"]: s for s in self.show()["sessions"]}

    def test_the_last_message_of_a_session(self) -> None:
        first = self.send("claude@h:a", "codex@h:b", subject="Login page")
        self.send("claude@h:a", "codex@h:b", "It is ready\nSecond line", reply_to=first)
        last = self.sessions()["claude@h:a"]["last"]
        self.assertEqual((last["title"], last["conversation"]), ("It is ready", first))
        self.assertIsNone(self.sessions()["codex@h:b"]["last"])

    def test_since_when_a_session_rests(self) -> None:
        self.away("codex@h:b", hours=600 / HOUR)
        self.session("claude@h:busy", status="busy")
        self.session("claude@h:watch", status="idle")
        self.db.touch_agent("claude@h:watch", metadata_update={"watching_at": self.clock()})
        found = self.sessions()
        seen = self.execute("SELECT last_seen FROM agents WHERE agent_id = 'codex@h:b'")[0][0]
        self.assertEqual(found["codex@h:b"]["last_seen"], seen // 60 * 60)
        self.assertIsNone(found["claude@h:busy"]["last_seen"])
        self.assertIsNone(found["claude@h:watch"]["last_seen"])  # its watcher calls every two seconds


class SpeedTest(ConversationTestCase):
    def test_10000_messages_stay_fast(self) -> None:
        now = self.clock()
        rows = []
        for i in range(1, 10001):
            group, reply = i % 5 == 1, i % 5 > 1
            # One request in two was answered, the others were archived
            expects = "one" if i % 5 == 1 else ""
            rows.append(
                (
                    i,
                    "codex@h:b" if reply and i % 10 > 5 else "claude@h:a",
                    "#wiki" if group else "claude@h:a" if reply and i % 10 > 5 else "codex@h:b",
                    now - (10000 - i) * 60,
                    expects,
                    i - i % 5 + 1 if reply else None,
                    "sb" if reply and i % 10 > 5 else "sa",
                    "" if group else "sa" if reply and i % 10 > 5 else "sb",
                )
            )
        conn = sqlite3.connect(self.base / "bus.db")
        with conn:
            conn.executemany(
                """INSERT INTO messages (id, from_agent, to_agent, body, created_at, topic, expects_reply, reply_to,
                from_key, to_key) VALUES (?, ?, ?, 'some text', ?, 'wiki', ?, ?, ?, ?)""",
                rows,
            )
            conn.execute(
                "INSERT INTO message_recipients (message_id, session_key, agent_id) "
                "SELECT m.id, s.k, s.n FROM messages m, (SELECT 'sb' AS k, 'codex@h:b' AS n UNION SELECT 'sc', 'x' "
                "UNION SELECT 'sd', 'y' UNION SELECT 'se', 'z') s WHERE m.to_agent = '#wiki'"
            )
        conn.close()
        for view in ("all", f"session:{session_id('codex@h:b')}"):
            durations = []
            for _ in range(5):
                start = time.perf_counter()
                self.show(view)
                durations.append(time.perf_counter() - start)
            # The target is 150 ms on a workstation; leave room for a loaded CI machine
            self.assertLess(min(durations), 0.6, view)


if __name__ == "__main__":
    unittest.main()
