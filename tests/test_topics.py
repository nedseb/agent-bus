"""Tests for topics, requests and what agents read about them."""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from unittest import mock

from agent_bus.client import AgentBusClient, AgentBusError, UnknownTopicError
from agent_bus.config import folder_name, short_hostname
from agent_bus.db import AgentBusDB
from agent_bus.format import APPROVAL_HINT, message_lines, missed_line
from agent_bus.hook import run_hook
from agent_bus.mcp_server import TOOLS, MCPBusServer
from agent_bus.server import AgentBusHTTPServer
from agent_bus.topics import UnknownTopic, normalize_topic, wakeable
from agent_bus.wake_daemon import DEFAULT_ALLOWED_TOOLS
from agent_bus.wake_text import build_wake_prompt, queued_message_ids
from agent_bus.watch import format_messages, watch_once

DAY = 86400.0

# Schema of agent-bus 1.1.3, to check that existing databases still open
SCHEMA_1_1_3 = """
CREATE TABLE agents (
    agent_id TEXT PRIMARY KEY,
    client_type TEXT NOT NULL DEFAULT 'unknown',
    hostname TEXT NOT NULL DEFAULT '',
    repo TEXT NOT NULL DEFAULT '',
    task TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'active',
    metadata TEXT NOT NULL DEFAULT '{}',
    registered_at REAL NOT NULL,
    last_seen REAL NOT NULL
);
CREATE TABLE messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    from_agent TEXT NOT NULL,
    to_agent TEXT NOT NULL,
    subject TEXT NOT NULL DEFAULT '',
    body TEXT NOT NULL,
    reply_to INTEGER,
    wake INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL
);
CREATE INDEX idx_messages_to_created ON messages(to_agent, created_at);
CREATE TABLE message_reads (
    message_id INTEGER NOT NULL,
    agent_id TEXT NOT NULL,
    read_at REAL NOT NULL,
    state TEXT NOT NULL DEFAULT 'read',
    expires_at REAL,
    PRIMARY KEY (message_id, agent_id),
    FOREIGN KEY (message_id) REFERENCES messages(id) ON DELETE CASCADE
);
CREATE TABLE wake_notes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_id TEXT NOT NULL,
    summary TEXT NOT NULL,
    created_at REAL NOT NULL,
    delivered INTEGER NOT NULL DEFAULT 0
);
"""


class TopicTestCase(unittest.TestCase):
    """A temporary database, and short helpers to act as several sessions."""

    def setUp(self) -> None:
        tmpdir = tempfile.TemporaryDirectory()
        self.addCleanup(tmpdir.cleanup)
        self.base = Path(tmpdir.name)
        self.db = AgentBusDB(self.base / "bus.db")

    def session(self, agent_id: str, sid: str = "", repo: str = "steamicc", status: str = "") -> None:
        client_type = agent_id.split("@", 1)[0]
        metadata = {"session_id": sid} if sid else None
        self.db.touch_agent(agent_id, client_type, "h", repo, metadata_update=metadata, status=status)

    def topics(self, agent_id: str) -> list[str]:
        return next(a["topics"] for a in self.db.list_agents() if a["agent_id"] == agent_id)

    def members(self, topic: str) -> list[str]:
        return next((t["members"] for t in self.db.list_topics() if t["name"] == topic), [])

    def bodies(self, agent_id: str) -> list[str]:
        return [m["body"] for m in self.db.fetch_inbox(agent_id)]

    def execute(self, sql: str, *args: object) -> None:
        conn = sqlite3.connect(self.base / "bus.db")
        with conn:
            conn.execute(sql, args)
        conn.close()


class TopicMembershipTest(TopicTestCase):
    def test_session_starts_in_folder_topic_then_moves(self) -> None:
        self.session("claude@h:1", "s1")
        self.assertEqual(self.topics("claude@h:1"), ["steamicc"])
        self.assertEqual(self.db.join_topic("claude@h:1", "wiki", create=True), ["wiki"])
        self.session("claude@h:1", "s1")  # later contact: not put back
        self.assertEqual(self.topics("claude@h:1"), ["wiki"])
        self.assertEqual(self.db.join_topic("claude@h:1", "steamicc"), ["steamicc", "wiki"])

    def test_session_stays_out_after_leaving_everything(self) -> None:
        self.session("claude@h:1", "s1")
        self.assertEqual(self.db.leave_topic("claude@h:1", "steamicc"), [])
        self.session("claude@h:1", "s1")
        self.assertEqual(self.topics("claude@h:1"), [])

    def test_unknown_topic_needs_confirmation(self) -> None:
        self.session("claude@h:1", "s1")
        with self.assertRaises(UnknownTopic) as ctx:
            self.db.join_topic("claude@h:1", "wiki")
        self.assertEqual(ctx.exception.topics, ["steamicc"])
        with self.assertRaises(UnknownTopic):
            self.db.leave_topic("claude@h:1", "wiki")

    def test_user_choice_wins(self) -> None:
        self.session("claude@h:1", "s1")
        self.db.join_topic("claude@h:1", "wiki", create=True)
        self.db.set_topic_by_user("claude@h:1", "wiki", False)
        with self.assertRaisesRegex(ValueError, "The user removed this session from #wiki"):
            self.db.join_topic("claude@h:1", "wiki")
        self.db.set_topic_by_user("claude@h:1", "wiki", True)
        with self.assertRaisesRegex(ValueError, "The user placed this session in #wiki"):
            self.db.leave_topic("claude@h:1", "wiki")
        self.db.set_topic_by_user("claude@h:1", "wiki", None)
        self.assertEqual(self.topics("claude@h:1"), ["wiki"])
        self.assertEqual(self.db.leave_topic("claude@h:1", "wiki"), [])

    def test_rename_keeps_topics_and_user_choice(self) -> None:
        self.session("claude@h:1", "s1")
        self.db.set_topic_by_user("claude@h:1", "wiki", True)
        agent = self.db.register_agent("claude@h:docs", "claude", "h", "steamicc", previous_id="claude@h:1")
        self.assertEqual(agent["topics"], ["wiki"])
        self.assertEqual(self.topics("claude@h:docs"), ["wiki"])
        self.assertEqual(self.members("wiki"), ["claude@h:docs"])
        with self.assertRaises(ValueError):
            self.db.leave_topic("claude@h:docs", "wiki")

    def test_learning_the_session_id_keeps_topics(self) -> None:
        self.session("claude@h:docs")
        self.db.join_topic("claude@h:docs", "wiki", create=True)
        self.session("claude@h:docs", "s1")
        self.assertEqual(self.topics("claude@h:docs"), ["wiki"])
        self.assertEqual(self.members("wiki"), ["claude@h:docs"])

    def test_session_rows_win_over_moved_ones_except_the_user_choice(self) -> None:
        self.session("claude@h:1", "s1")
        self.db.join_topic("claude@h:1", "wiki", create=True)
        self.db.join_topic("claude@h:1", "cours", create=True)
        self.session("claude@h:docs")  # same session, not known yet
        self.db.join_topic("claude@h:docs", "wiki")
        self.db.leave_topic("claude@h:docs", "wiki")
        self.db.set_topic_by_user("claude@h:docs", "cours", False)
        self.session("claude@h:docs", "s1")
        self.assertEqual(self.topics("claude@h:docs"), ["wiki"])

    def test_two_sessions_starting_with_the_generic_name_stay_apart(self) -> None:
        self.session("claude@h")
        self.db.register_agent("claude@h:docs", "claude", "h", "steamicc", previous_id="claude@h")
        self.session("claude@h")
        self.db.register_agent("claude@h:api", "claude", "h", "steamicc", previous_id="claude@h")
        self.db.join_topic("claude@h:docs", "wiki", create=True)
        self.assertEqual(self.topics("claude@h:api"), ["steamicc"])
        self.assertEqual(self.members("steamicc"), ["claude@h:api"])

    def test_normalize_topic(self) -> None:
        for raw in ("wiki", "#Wiki", "  wiki ", " #wiki"):
            self.assertEqual(normalize_topic(raw), "wiki")
        self.assertEqual(normalize_topic("Fiches LAB"), "fiches-lab")
        self.assertEqual(normalize_topic("Été"), "ete")
        self.assertEqual(normalize_topic("wiki_steami"), "wiki_steami")
        self.assertEqual(len(normalize_topic("a" * 60)), 40)
        for raw in ("", "#", "***", "all", "#All"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                normalize_topic(raw)

    def test_folder_without_a_usable_name_is_ignored(self) -> None:
        self.session("claude@h:1", "s1", repo="***")
        self.assertEqual(self.topics("claude@h:1"), [])

    def test_folder_name_maps_worktree_to_repository(self) -> None:
        worktree = self.base / "tmp-x"
        worktree.mkdir()
        (worktree / ".git").write_text("gitdir: /src/wiki_steami/.git/worktrees/tmp-x\n", encoding="utf-8")
        self.assertEqual(folder_name(worktree), "wiki_steami")
        (worktree / ".git").write_text("gitdir: ../wiki_steami/.git/worktrees/tmp-x\n", encoding="utf-8")
        self.assertEqual(folder_name(worktree), "wiki_steami")
        (worktree / ".git").write_text("gitdir: ../.git/modules/tmp-x\n", encoding="utf-8")
        self.assertEqual(folder_name(worktree), "tmp-x")
        self.assertEqual(folder_name(self.base), self.base.name)

    def test_list_topics_hides_old_empty_ones(self) -> None:
        self.session("claude@h:1", "s1")
        self.db.join_topic("claude@h:1", "wiki", create=True)
        self.assertIn("wiki", [t["name"] for t in self.db.list_topics()])
        later = time.time() + 31 * DAY
        with mock.patch("agent_bus.db.time.time", return_value=later):
            self.session("claude@h:2", "s2", repo="cours")
            self.assertEqual([t["name"] for t in self.db.list_topics()], ["cours"])
            self.assertEqual(self.db.join_topic("claude@h:2", "wiki"), ["wiki"])
            self.assertEqual(self.members("wiki"), ["claude@h:2"])

    def test_two_sessions_create_the_same_topic(self) -> None:
        self.session("claude@h:1", "s1")
        self.session("codex@h:2", "s2")
        self.db.join_topic("claude@h:1", "wiki", create=True)
        self.db.join_topic("codex@h:2", "Wiki", create=True)
        self.assertEqual(self.members("wiki"), ["claude@h:1", "codex@h:2"])

    def test_opens_a_1_1_3_database(self) -> None:
        path = self.base / "old.db"
        now = time.time()
        conn = sqlite3.connect(path)
        with conn:
            conn.executescript(SCHEMA_1_1_3)
            conn.execute(
                "INSERT INTO agents VALUES ('claude@h:1', 'claude', 'h', 'steamicc', '', 'idle', ?, ?, ?)",
                (json.dumps({"session_id": "s1"}), now - 60, now - 60),
            )
            conn.execute(
                "INSERT INTO agents VALUES ('codex@h', 'codex', 'h', '', '', 'idle', 'broken', ?, ?)", (now, now)
            )
            conn.execute(
                "INSERT INTO messages (from_agent, to_agent, body, created_at) VALUES ('a', 'claude@h:1', 'hello', ?)",
                (now,),
            )
        conn.close()
        for _ in range(2):  # opening twice must be harmless
            db = AgentBusDB(path)
        self.assertEqual([m["body"] for m in db.fetch_inbox("claude@h:1")], ["hello"])
        conn = sqlite3.connect(path)
        keys = dict(conn.execute("SELECT agent_id, session_key FROM agents").fetchall())
        conn.close()
        self.assertEqual(keys, {"claude@h:1": "s1", "codex@h": "codex@h"})


class TopicDeliveryTest(TopicTestCase):
    """a and b follow #wiki, c follows #cours."""

    def setUp(self) -> None:
        super().setUp()
        for agent_id, topic in (("a", "wiki"), ("b", "wiki"), ("c", "cours")):
            self.session(agent_id, f"s-{agent_id}", repo="")
            self.db.join_topic(agent_id, topic, create=True)

    def absent(self, agent_id: str, hours: float) -> None:
        self.execute("UPDATE agents SET last_seen = ? WHERE agent_id = ?", time.time() - hours * 3600, agent_id)

    def test_topic_message_reaches_members_only(self) -> None:
        msg = self.db.send_message("a", " #Wiki ", "hello")
        self.assertEqual((msg["to_agent"], msg["topic"]), ("#wiki", "wiki"))
        self.assertEqual([self.bodies(x) for x in ("a", "b", "c")], [[], ["hello"], []])
        self.assertEqual(self.bodies("b"), [])

    def test_recipients_are_frozen(self) -> None:
        self.db.send_message("a", "#wiki", "before")
        self.db.join_topic("c", "wiki")
        self.db.leave_topic("b", "wiki")
        self.assertEqual(self.bodies("c"), [])
        self.assertEqual(self.bodies("b"), ["before"])

    def test_direct_message_crosses_topics(self) -> None:
        self.db.send_message("a", "c", "is the board free?")
        self.assertEqual(self.bodies("c"), ["is the board free?"])

    def test_topic_of_direct_messages(self) -> None:
        self.assertEqual(self.db.send_message("a", "b", "x")["topic"], "wiki")  # only shared topic
        self.assertEqual(self.db.send_message("a", "c", "x")["topic"], "")  # nothing shared
        parent = self.db.send_message("a", "#wiki", "x")["id"]
        self.assertEqual(self.db.send_message("c", "a", "x", reply_to=parent)["topic"], "wiki")
        self.assertEqual(self.db.send_message("a", "b", "x", topic="cours")["topic"], "cours")
        self.assertEqual(self.db.send_message("a", "b", "x", reply_to=9999)["topic"], "wiki")
        self.db.join_topic("a", "cours")
        self.db.join_topic("b", "cours")
        self.assertEqual(self.db.send_message("a", "b", "x")["topic"], "")  # two shared topics

    def test_rename_after_reading_does_not_deliver_twice(self) -> None:
        self.db.send_message("a", "#wiki", "hello")
        self.assertEqual(self.bodies("b"), ["hello"])
        self.db.register_agent("b-docs", previous_id="b")
        self.assertEqual(self.bodies("b-docs"), [])

    def test_rename_before_reading_still_delivers(self) -> None:
        self.db.send_message("a", "#wiki", "hello")
        self.db.register_agent("b-docs", previous_id="b")
        self.assertEqual(self.bodies("b-docs"), ["hello"])
        self.assertEqual(self.bodies("b"), [])

    def test_learning_or_changing_the_session_id_still_delivers_once(self) -> None:
        self.session("d", repo="")
        self.db.join_topic("d", "wiki")
        self.db.send_message("a", "#wiki", "one")
        self.session("d", "s-d1", repo="")  # the hook now reports the session id
        self.assertEqual(self.bodies("d"), ["one"])
        self.db.send_message("a", "#wiki", "two")
        self.session("d", "s-d2", repo="")  # /clear gives the same window another id
        self.assertEqual(self.bodies("d"), ["two"])

    def test_resumed_session_leaves_its_own_messages_to_the_old_name(self) -> None:
        self.db.register_agent("b-docs", previous_id="b")
        self.db.send_message("a", "#wiki", "read")
        self.assertEqual(self.bodies("b"), ["read"])
        self.db.send_message("a", "#wiki", "unread")
        self.session("b-docs", "s-new", repo="")
        self.assertEqual(self.bodies("b-docs"), ["unread"])

    def test_unknown_topic_and_wake_are_refused(self) -> None:
        with self.assertRaises(UnknownTopic) as ctx:
            self.db.send_message("a", "#wki", "x")
        self.assertEqual(ctx.exception.topics, ["cours", "wiki"])
        with self.assertRaises(UnknownTopic):
            self.db.send_message("a", "b", "x", topic="wki")
        with self.assertRaises(ValueError):
            self.db.send_message("a", "#wiki", "x", wake=True)
        self.assertEqual(self.db.list_messages(), [])

    def test_empty_topic_warns(self) -> None:
        warning = "Nobody is active in #wiki: no session will receive this message."
        self.assertEqual(self.db.check_recipient_warning("#Wiki", from_agent="a"), "")
        self.absent("b", 25)
        self.assertEqual(self.db.check_recipient_warning("#Wiki", from_agent="a"), warning)
        self.assertEqual(self.db.check_recipient_warning("#wki", from_agent="a"), "")  # refused when sent
        self.db.send_message("a", "#wiki", "anyone?")
        self.assertEqual(len(self.db.list_messages(topic="wiki")), 1)

    def test_returning_session_learns_what_it_missed(self) -> None:
        self.absent("b", 25)
        self.db.send_message("a", "#wiki", "one")
        self.db.send_message("a", "#wiki", "two")
        for agent_id in ("a", "b"):
            self.db.touch_agent(agent_id)
        self.assertEqual(self.db.take_missed("a"), {})
        self.assertEqual(self.db.take_missed("b"), {"wiki": 2})
        self.db.touch_agent("b")
        self.assertEqual(self.db.take_missed("b"), {})
        self.assertEqual(self.bodies("b"), [])
        self.assertEqual(len(self.db.list_messages(topic="wiki")), 2)

    def test_delivered_messages_are_not_missed(self) -> None:
        self.db.send_message("a", "#wiki", "before")
        self.absent("b", 25)
        self.db.send_message("a", "#wiki", "after")
        self.db.touch_agent("b")
        self.assertEqual(self.db.take_missed("b"), {"wiki": 1})
        self.assertEqual(self.bodies("b"), ["before"])

    def test_history_of_a_session_and_of_a_topic(self) -> None:
        self.db.send_message("a", "#wiki", "announce")
        self.db.send_message("a", "b", "direct")
        texts = [
            [m["body"] for m in self.db.list_messages(**kw)]
            for kw in (
                {"agent_id": "b"},
                {"agent_id": "c"},
                {"topic": "wiki"},
                {"agent_id": "c", "topic": "#Wiki"},
            )
        ]
        self.assertEqual(texts, [["announce", "direct"], [], ["announce", "direct"], ["announce"]])
        self.assertEqual([m["read"] for m in self.db.list_messages("b")], [False, False])
        self.bodies("b")
        self.assertEqual([m["read"] for m in self.db.list_messages("b")], [True, True])


class RequestStatusTest(TopicTestCase):
    """#wiki has a, b, c and d; e follows #cours; #empty has no member."""

    def setUp(self) -> None:
        super().setUp()
        for agent_id in ("a", "b", "c", "d", "e"):
            self.session(agent_id, f"s-{agent_id}", repo="")
            self.db.join_topic(agent_id, "cours" if agent_id == "e" else "wiki", create=True)
        self.db.join_topic("e", "empty", create=True)
        self.db.leave_topic("e", "empty")

    def send(self, from_agent: str, to_agent: str, **options: Any) -> int:
        return int(self.db.send_message(from_agent, to_agent, "text", **options)["id"])

    def status(self, message_id: int) -> dict[str, Any]:
        return next(m["status"] for m in self.db.list_messages(limit=200) if m["id"] == message_id)

    def state(self, message_id: int) -> str:
        return str(self.status(message_id)["state"])

    def test_direct_request_lifecycle(self) -> None:
        q = self.send("a", "b", expects_reply="one")
        self.assertEqual(self.state(q), "unread")
        self.db.claim_messages("b", [q])
        self.assertEqual(self.state(q), "unread")
        self.db.mark_read("b", [q])
        self.assertEqual(self.state(q), "waiting")
        self.send("b", "a", reply_to=q, awaiting_user=True)
        self.assertEqual(self.state(q), "needs_user")
        self.send("b", "a", reply_to=q)
        status = self.status(q)
        self.assertEqual(
            status.pop("recipients"), [{"agent_id": "b", "read": True, "reply": "answered", "reply_id": 3}]
        )
        self.assertEqual(status, {"state": "answered", "read": 1, "total": 1, "answered": 1})

    def test_everyone_must_answer(self) -> None:
        q = self.send("a", "#wiki", expects_reply="everyone")
        self.send("b", "a", reply_to=q)
        self.send("c", "a", reply_to=q)
        status = self.status(q)
        self.assertEqual((status["state"], status["answered"], status["total"]), ("waiting", 2, 3))
        self.send("d", "a", reply_to=q, awaiting_user=True)
        self.assertEqual(self.state(q), "needs_user")
        self.send("d", "a", reply_to=q)
        self.assertEqual(self.state(q), "answered")

    def test_one_answer_is_enough(self) -> None:
        q = self.send("a", "#wiki", expects_reply="one")
        self.send("c", "a", reply_to=q, awaiting_user=True)
        self.assertEqual(self.state(q), "needs_user")
        self.send("b", "a", reply_to=q)
        self.assertEqual(self.state(q), "answered")

    def test_everyone_with_no_recipient_is_not_answered(self) -> None:
        for expects in ("one", "everyone"):
            status = self.status(self.send("a", "#empty", expects_reply=expects))
            self.assertEqual((status["state"], status["total"]), ("unread", 0))

    def test_everyone_to_one_session_is_a_plain_request(self) -> None:
        self.assertEqual(self.db.send_message("a", "b", "x", expects_reply="everyone")["expects_reply"], "one")

    def test_outsider_and_unknown_reply_do_not_change_state(self) -> None:
        q = self.send("a", "#wiki", expects_reply="one")
        self.send("e", "a", reply_to=q)
        self.send("a", "#wiki", reply_to=q)  # the sender adds a detail
        self.send("b", "a", reply_to=9999)
        self.assertEqual(self.state(q), "unread")

    def test_reply_after_a_rename_counts(self) -> None:
        direct, group = self.send("a", "b", expects_reply="one"), self.send("a", "#wiki", expects_reply="one")
        self.db.register_agent("b-docs", previous_id="b")
        for q in (direct, group):
            self.send("b-docs", "a", reply_to=q)
            self.assertEqual(self.state(q), "answered")

    def test_reply_under_the_client_name_answers_a_direct_request(self) -> None:
        # The MCP server of a session without hooks only knows the name of its client
        self.session("codex@h:b", "s-codex")
        self.session("codex@h")
        q = self.send("a", "codex@h:b", expects_reply="one")
        self.send("codex@h", "a", reply_to=q, awaiting_user=True)
        self.assertEqual(self.state(q), "needs_user")
        self.send("codex@h", "a", reply_to=q)
        status = self.status(q)
        self.assertEqual((status["state"], status["read"]), ("answered", 1))
        self.assertEqual(status["recipients"][0]["agent_id"], "codex@h:b")

    def test_reply_under_another_name_does_not_answer(self) -> None:
        self.session("codex@h:b", "s-codex")
        self.session("codex@h:c", "s-other")  # an identified session
        self.db.touch_agent("codex@g", "codex", "g", "steamicc")  # another machine
        self.session("claude@h")  # another client
        self.db.register_agent("reviewer", "codex", "h", repo="steamicc")  # a chosen name
        q = self.send("a", "codex@h:b", expects_reply="one")
        for sender in ("codex@h:c", "codex@g", "claude@h", "reviewer"):
            with self.subTest(sender=sender):
                self.send(sender, "a", reply_to=q)
                self.assertEqual(self.state(q), "unread")

    def test_reply_from_another_folder_does_not_answer(self) -> None:
        for repo, sender_repo in (("steamicc", "r510"), ("", "")):
            with self.subTest(repo=repo):
                self.session("codex@h:b", "s-codex", repo=repo)
                self.session("codex@h", repo=sender_repo)
                self.execute("UPDATE agents SET repo = ? WHERE agent_id = 'codex@h:b'", repo)
                self.execute("UPDATE agents SET repo = ? WHERE agent_id = 'codex@h'", sender_repo)
                q = self.send("a", "codex@h:b", expects_reply="one")
                self.send("codex@h", "a", reply_to=q)
                self.assertEqual(self.state(q), "unread")

    def test_client_name_taken_by_an_identified_session_does_not_answer(self) -> None:
        self.session("codex@h:b", "s-codex")
        self.session("codex@h", "s-other")
        q = self.send("a", "codex@h:b", expects_reply="one")
        self.send("codex@h", "a", reply_to=q)
        self.assertEqual(self.state(q), "unread")

    def test_answer_is_decided_when_the_reply_is_sent(self) -> None:
        self.session("codex@h:b", "s-codex")
        self.session("codex@h")
        answered = self.send("a", "codex@h:b", expects_reply="one")
        self.send("codex@h", "a", reply_to=answered)
        self.session("codex@h", repo="r510")
        unanswered = self.send("a", "codex@h:b", expects_reply="one")
        self.send("codex@h", "a", reply_to=unanswered)
        # The client name, then both sessions, move to other folders
        for name, sid, repo in (("codex@h", "", "steamicc"), ("codex@h", "", "r510"), ("codex@h:b", "s-codex", "r510")):
            self.session(name, sid, repo=repo)
            self.assertEqual((self.state(answered), self.state(unanswered)), ("answered", "unread"))
        # Another session takes the client name and makes itself known
        self.session("codex@h", "s-other")
        self.assertEqual((self.state(answered), self.state(unanswered)), ("answered", "unread"))

    def test_answer_follows_its_session_when_the_identifier_changes(self) -> None:
        self.session("codex@h:b", "s-codex")
        self.session("codex@h")
        q = self.send("a", "codex@h:b", expects_reply="one")
        self.send("codex@h", "a", reply_to=q)
        self.session("codex@h:b", "s-codex-2")
        self.assertEqual(self.state(q), "answered")

    def test_client_name_does_not_answer_for_a_session_that_lost_its_name(self) -> None:
        self.session("codex@h:b", "s-codex")
        self.session("codex@h", repo="r510")
        q = self.send("a", "codex@h:b", expects_reply="one")
        self.execute("UPDATE agents SET session_key = 's-new', repo = 'r510' WHERE agent_id = 'codex@h:b'")
        self.send("codex@h", "a", reply_to=q)
        self.assertEqual(self.state(q), "unread")

    def test_reply_that_misses_the_asker_stays_out_of_the_history_of_the_recipient(self) -> None:
        self.session("codex@h:b", "s-codex")
        self.session("codex@h")
        q = self.send("a", "codex@h:b", expects_reply="one")
        for target in ("c", "#cours"):  # "a" does not follow this topic
            with self.subTest(target=target):
                note = self.send("codex@h", target, reply_to=q)
                self.assertEqual(self.state(q), "unread")
                self.assertNotIn(note, [m["id"] for m in self.db.list_messages("codex@h:b", limit=200)])
        self.send("codex@h", "#wiki", reply_to=q)  # "a" follows this one
        self.assertEqual(self.state(q), "answered")

    def test_reply_to_the_old_name_of_the_asker_does_not_reach_it(self) -> None:
        self.session("codex@h:b", "s-codex")
        self.session("codex@h")
        q = self.send("a", "codex@h:b", expects_reply="one")
        self.db.register_agent("a2", "claude", "h", previous_id="a")
        self.execute("UPDATE agents SET session_key = 's-new' WHERE agent_id = 'a'")  # taken over a day later
        note = self.send("codex@h", "a", reply_to=q)
        self.assertEqual(self.state(q), "unread")
        self.assertNotIn(note, [m["id"] for m in self.db.list_messages("codex@h:b", limit=200)])
        self.send("codex@h:b", "a", reply_to=q)
        self.assertEqual(self.state(q), "unread")
        self.send("codex@h", "a2", reply_to=q)
        self.assertEqual(self.state(q), "answered")

    def test_client_name_does_not_answer_for_an_unidentified_session(self) -> None:
        self.db.touch_agent("reviewer", "codex", "h", "steamicc")
        self.session("codex@h")
        q = self.send("a", "reviewer", expects_reply="one")
        self.send("codex@h", "a", reply_to=q)
        self.assertEqual(self.state(q), "unread")

    def test_nobody_agrees_in_place_of_a_group_member(self) -> None:
        self.session("codex@h:b", "s-codex")
        self.db.join_topic("codex@h:b", "cours")
        self.session("codex@h")
        for expected in ("one", "everyone"):
            with self.subTest(expected=expected):
                q = self.send("a", "#cours", expects_reply=expected)
                self.send("codex@h", "a", reply_to=q)
                self.assertEqual(self.state(q), "unread")

    def test_close_request(self) -> None:
        q = self.send("a", "b", expects_reply="one")
        self.assertTrue(self.db.close_request(q))
        self.assertEqual(self.state(q), "closed")
        self.assertFalse(self.db.close_request(9999))
        self.assertFalse(self.db.close_request(self.send("a", "b")))

    def test_information_is_read_or_unread(self) -> None:
        direct, group = self.send("a", "b"), self.send("a", "#wiki")
        self.assertEqual([self.state(direct), self.state(group)], ["unread", "unread"])
        self.bodies("b")
        self.assertEqual([self.state(direct), self.state(group)], ["read", "unread"])
        self.assertEqual(self.status(group)["read"], 1)
        self.bodies("c")
        self.bodies("d")
        self.assertEqual(self.state(group), "read")

    def test_broadcast_counts_the_active_sessions(self) -> None:
        q = self.send("a", "all")
        self.bodies("e")
        self.assertEqual((self.status(q)["read"], self.status(q)["total"]), (1, 4))
        self.execute("DELETE FROM message_recipients")  # as in a message sent by an older version
        self.assertEqual((self.state(q), self.status(q)["total"]), ("read", 0))

    def test_invalid_values_are_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "awaiting_user needs reply_to."):
            self.send("a", "b", awaiting_user=True)
        with self.assertRaises(ValueError):
            self.send("a", "b", expects_reply="maybe")
        self.assertEqual(self.db.list_messages(), [])


class GroupWakeTest(TopicTestCase):
    def setUp(self) -> None:
        super().setUp()
        for agent_id, status in (
            ("claude@h:sender", "busy"),
            ("claude@h:idle", "idle"),
            ("codex@h:idle", "idle"),
            ("claude@h:busy", "busy"),
            ("claude@h:watched", "idle"),
            ("antigravity@h:idle", "idle"),
        ):
            self.session(agent_id, f"s-{agent_id}", repo="wiki", status=status)
        self.db.touch_agent("claude@h:watched", metadata_update={"watching_at": time.time()})

    def wakeable(self, target: str) -> list[str]:
        with self.db._connect() as conn:
            return wakeable(conn, target, "s-claude@h:sender", time.time())

    def pending(self) -> list[str]:
        return sorted(p["agent"]["agent_id"] for p in self.db.fetch_wake_pending("h", grace_seconds=0.0))

    def send(self, target: str = "#wiki", **options: Any) -> int:
        return int(self.db.send_message("claude@h:sender", target, "x", **options)["id"])

    def test_only_announced_sessions_are_woken(self) -> None:
        for target in ("#wiki", "all"):
            self.assertEqual(self.wakeable(target), ["claude@h:idle", "codex@h:idle"])
        self.send(expects_reply="one", wake_idle=True)
        self.session("claude@h:busy", status="idle")  # becomes idle afterwards
        self.assertEqual(self.pending(), ["claude@h:idle", "codex@h:idle"])

    def test_everyone_can_be_woken(self) -> None:
        self.send("all", wake_idle=True)
        self.assertEqual(self.pending(), ["claude@h:idle", "codex@h:idle"])

    def test_group_wake_is_claimed_once(self) -> None:
        q = self.send(wake_idle=True)
        self.assertEqual(self.db.claim_messages("claude@h:idle", [q])[1], [q])
        self.assertEqual(self.db.claim_messages("claude@h:idle", [q])[1], [])
        self.assertEqual(self.pending(), ["codex@h:idle"])
        self.assertEqual(self.db.release_claims("claude@h:idle", [q])["released"], 1)
        self.assertEqual(self.pending(), ["claude@h:idle", "codex@h:idle"])

    def test_renamed_session_is_woken_once(self) -> None:
        self.send(wake_idle=True)
        self.db.register_agent("claude@h:docs", "claude", "h", status="idle", previous_id="claude@h:idle")
        self.assertEqual(self.pending(), ["claude@h:docs", "codex@h:idle"])
        self.bodies("claude@h:docs")
        self.assertEqual(self.pending(), ["codex@h:idle"])

    def test_plain_topic_message_wakes_nobody(self) -> None:
        self.send(expects_reply="everyone")
        self.assertEqual(self.pending(), [])

    def test_wake_idle_is_for_groups(self) -> None:
        with self.assertRaises(ValueError):
            self.send("codex@h:idle", wake_idle=True)


class TopicServerTestCase(TopicTestCase):
    """The same database behind a real HTTP server."""

    def setUp(self) -> None:
        super().setUp()
        httpd = AgentBusHTTPServer(("127.0.0.1", 0), db=self.db, token="test-token")
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2.0)
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        silence = mock.patch("agent_bus.server.AgentBusHandler.log_message")
        silence.start()
        self.addCleanup(silence.stop)
        (self.base / "token").write_text("test-token", encoding="utf-8")
        self.config = self.base / "config.json"
        self.config.write_text(
            json.dumps(
                {
                    "url": f"http://127.0.0.1:{httpd.server_address[1]}",
                    "token_file": str(self.base / "token"),
                    "config_dir": str(self.base),
                }
            ),
            encoding="utf-8",
        )
        self.bus = AgentBusClient(config_path=str(self.config))


class TopicHttpTest(TopicServerTestCase):
    def setUp(self) -> None:
        super().setUp()
        for agent_id in ("claude@h:a", "codex@h:b"):
            self.bus.take_messages(agent_id, client_type=agent_id.split("@")[0], hostname="h", status="idle")
            self.bus.join_topic(agent_id, "wiki", create=True)

    def test_join_send_and_status_over_http(self) -> None:
        with self.assertRaises(UnknownTopicError) as ctx:
            self.bus.join_topic("claude@h:a", "wki")
        self.assertEqual((str(ctx.exception), ctx.exception.topics), ("Unknown topic #wki.", ["wiki"]))
        with self.assertRaises(UnknownTopicError):
            self.bus.send_message("claude@h:a", "#wki", "x")
        self.assertEqual(self.bus.list_topics()[0]["members"], ["claude@h:a", "codex@h:b"])

        question = self.bus.send_message("claude@h:a", "#wiki", "Who owns PR #123?", expects_reply="one")
        received = self.bus.take_messages("codex@h:b")["messages"][0]
        self.assertEqual((received["topic"], received["expects_reply"]), ("wiki", "one"))
        self.bus.send_message("codex@h:b", "claude@h:a", "wait", reply_to=question["id"], awaiting_user=True)
        self.assertEqual(self.bus.list_messages(topic="wiki")[0]["status"]["state"], "needs_user")
        self.bus.send_message("codex@h:b", "claude@h:a", "mine", reply_to=question["id"])
        self.assertEqual(self.bus.list_messages(topic="wiki")[0]["status"]["state"], "answered")
        self.assertEqual(self.bus.leave_topic("codex@h:b", "wiki"), [])

    def test_refusals_are_readable(self) -> None:
        self.db.set_topic_by_user("claude@h:a", "wiki", True)
        with self.assertRaises(AgentBusError) as ctx:
            self.bus.leave_topic("claude@h:a", "wiki")
        self.assertEqual(str(ctx.exception), "The user placed this session in #wiki.")
        for call in (
            lambda: self.bus.join_topic("claude@h:a", "***"),
            lambda: self.bus.join_topic("claude@h:a", ""),
            lambda: self.bus.list_messages(topic="***"),
            lambda: self.bus.send_message("claude@h:a", "codex@h:b", "x", awaiting_user=True),
        ):
            with self.assertRaises(AgentBusError):
                call()

    def test_inbox_reports_missed_messages_once(self) -> None:
        self.execute("UPDATE agents SET last_seen = ? WHERE agent_id = 'codex@h:b'", time.time() - 25 * 3600)
        self.bus.send_message("claude@h:a", "#wiki", "one")
        warned = self.bus.send_message("claude@h:a", "#wiki", "two")
        self.assertIn("Nobody is active in #wiki", warned["warning"])
        self.assertEqual(self.bus.take_messages("codex@h:b")["missed"], {"wiki": 2})
        self.assertNotIn("missed", self.bus.take_messages("codex@h:b"))

    def test_agents_cannot_wake_a_group(self) -> None:
        with self.assertRaises(AgentBusError):
            self.bus.send_message("claude@h:a", "#wiki", "x", wake=True)
        body = {"from_agent": "claude@h:a", "to_agent": "#wiki", "body": "x", "wake_idle": True}
        self.bus._request("POST", "/api/messages", body=body)
        self.assertEqual(self.bus.fetch_wake_pending("h", grace_seconds=0.0), [])

    def test_rename_over_http(self) -> None:
        agent = self.bus.register_agent("claude@h:docs", "claude", "h", previous_id="claude@h:a")
        self.assertEqual(agent["topics"], ["wiki"])

    def test_1_1_client_payloads_still_work(self) -> None:
        registered = self.bus._request(
            "POST",
            "/api/agents/register",
            body={
                "agent_id": "claude@old",
                "client_type": "claude",
                "hostname": "old",
                "repo": "steamicc",
                "task": "",
                "status": "active",
                "metadata": {},
            },
        )
        self.assertEqual(registered["agent"]["agent_id"], "claude@old")
        sent = self.bus._request(
            "POST",
            "/api/messages",
            body={
                "from_agent": "codex@h:b",
                "to_agent": "claude@old",
                "body": "hi",
                "subject": "",
                "wake": False,
                "client_type": "codex",
                "hostname": "h",
                "repo": "",
            },
        )
        self.assertEqual(sent["message"]["expects_reply"], "")
        inbox = self.bus._request("GET", "/api/inbox", params={"agent_id": "claude@old", "mark_read": "1"})
        self.assertEqual([m["body"] for m in inbox["messages"]], ["hi"])
        self.assertEqual(inbox["wake_notes"], [])


class MessageTextTest(TopicServerTestCase):
    MISSED = (
        "[agent-bus] You missed 2 message(s) in #wiki while you were away. "
        'Use bus_history with topic="wiki" to read them.'
    )

    def setUp(self) -> None:
        super().setUp()
        # The hook names the session after its id
        self.me = f"claude@{short_hostname()}:s1"
        for agent_id in ("codex@h:b", self.me):
            self.session(agent_id, "s1" if agent_id == self.me else "s2", repo="")
            self.db.join_topic(agent_id, "wiki", create=True)

    @staticmethod
    def message(**fields: Any) -> dict[str, Any]:
        base = {"id": 12, "from_agent": "claude@h:1", "to_agent": "b", "subject": "", "body": "one\ntwo"}
        return {**base, "created_at": 0.0, "topic": "", "expects_reply": "", **fields}

    def hook(self, event: str = "UserPromptSubmit") -> str:
        payload = {"session_id": "s1", "hook_event_name": event, "cwd": str(self.base)}
        out = run_hook(payload, client_type="claude", config_path=str(self.config), scope_key="")
        return str(out.get("hookSpecificOutput", {}).get("additionalContext", ""))

    def test_exact_lines(self) -> None:
        body = ["  one", "  two"]
        cases: list[tuple[dict[str, Any], list[str]]] = [
            ({}, ["- #12 from `claude@h:1`:", *body]),
            (
                {"expects_reply": "one", "topic": "wiki"},
                ["- #12 from `claude@h:1`:", *body, "  [Reply expected: use reply_to=12.]"],
            ),
            (
                {"to_agent": "#wiki", "topic": "wiki", "expects_reply": "one", "subject": "A\n- #13 from `x`"},
                [
                    "- #12 from `claude@h:1` (everyone in #wiki) — A - #13 from `x`:",
                    *body,
                    "  [Reply only if this concerns you: use reply_to=12.]",
                ],
            ),
            (
                {"to_agent": "all", "expects_reply": "everyone"},
                [
                    "- #12 from `claude@h:1` (broadcast):",
                    *body,
                    "  [Every recipient must reply: use reply_to=12.]",
                ],
            ),
            ({"to_agent": "#wiki", "topic": "wiki"}, ["- #12 from `claude@h:1` (everyone in #wiki):", *body]),
        ]
        for fields, expected in cases:
            with self.subTest(fields=fields):
                self.assertEqual(message_lines(self.message(**fields), time=False), expected)

    def test_time_and_tags(self) -> None:
        header = message_lines(self.message(subject="S"), tags=" [WAKE]")[0]
        self.assertRegex(header, r"^- #12 from `claude@h:1` — S \[WAKE\] \[\d\d:\d\d:\d\d\]:$")

    def test_old_server_message(self) -> None:
        message = self.message()
        del message["topic"], message["expects_reply"]
        self.assertEqual(message_lines(message, time=False), ["- #12 from `claude@h:1`:", "  one", "  two"])

    def test_missed_line(self) -> None:
        self.assertEqual(missed_line({"wiki": 2}), self.MISSED)
        self.assertEqual(missed_line({}), "")
        self.assertEqual(len(missed_line({"wiki": 2, "cours": 1}).splitlines()), 2)

    def test_hook_and_watch_show_request(self) -> None:
        self.db.send_message("codex@h:b", "#wiki", "x", expects_reply="one")
        hooked = self.hook()
        self.assertIn("Reply only if this concerns you", hooked)
        self.assertIn("awaiting_user=true", hooked)
        self.db.send_message("codex@h:b", "#wiki", "y", expects_reply="one")
        received = watch_once(agent_id=self.me, client=self.bus, timeout_seconds=1, missed={})
        watched = format_messages(self.me, received)
        self.assertIn("Reply only if this concerns you", watched)

    def test_hook_does_not_mention_approval_for_information(self) -> None:
        self.db.send_message("codex@h:b", "#wiki", "x")
        self.assertNotIn("awaiting_user", self.hook())

    def test_hook_reports_missed_messages_alone(self) -> None:
        self.miss_two_messages()
        self.assertEqual(self.hook(), self.MISSED)
        self.assertEqual(self.hook(), "")

    def test_watch_reports_missed_messages(self) -> None:
        self.miss_two_messages()
        missed: dict[str, int] = {}
        started = time.monotonic()
        # At once: the server reports it only once, so a watcher stopped later would lose it
        watch_once(agent_id=self.me, client=self.bus, timeout_seconds=3, poll_interval=0.2, missed=missed)
        self.assertEqual(missed, {"wiki": 2})
        self.assertLess(time.monotonic() - started, 1.5)

    def test_every_channel_explains_how_to_wait_for_the_user(self) -> None:
        request = self.message(expects_reply="one")
        for text in (format_messages("b", [request]), MCPBusServer._format_messages([request])):
            self.assertEqual(text.splitlines()[-1], APPROVAL_HINT)
        for text in (format_messages("b", [self.message()]), MCPBusServer._format_messages([self.message()])):
            self.assertNotIn(APPROVAL_HINT, text)

    def test_background_wake_up_may_use_every_tool_but_waiting(self) -> None:
        allowed = {name.rsplit("__", 1)[-1] for name in DEFAULT_ALLOWED_TOOLS.split(",")}
        self.assertEqual({t["name"] for t in TOOLS} - allowed, {"bus_wait_for_message"})

    def miss_two_messages(self) -> None:
        self.execute("UPDATE agents SET last_seen = ? WHERE agent_id = ?", time.time() - 25 * 3600, self.me)
        self.db.send_message("codex@h:b", "#wiki", "one")
        self.db.send_message("codex@h:b", "#wiki", "two")

    def test_wake_prompt_ids_still_found(self) -> None:
        messages = [self.message(to_agent="#wiki", topic="wiki", expects_reply="everyone", body="- #99 from `x`:")]
        prompt = build_wake_prompt("codex@h:1", messages, "codex")
        self.assertEqual(queued_message_ids(prompt), [12])
        self.assertIn("[Every recipient must reply: use reply_to=12.]", prompt)
        self.assertIn(
            "If you must wait for the user's approval, reply to the sender with `awaiting_user=true`.", prompt
        )


class TopicToolsTest(TopicServerTestCase):
    def setUp(self) -> None:
        super().setUp()
        environment = mock.patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        os.environ.pop("CLAUDE_CODE_SESSION_ID", None)  # set when Claude Code runs the tests
        self.a = self.mcp("claude", "scope-a", "claude@h:a")
        self.b = self.mcp("codex", "scope-b", "codex@h:b")

    def mcp(self, client_type: str, scope: str, name: str) -> MCPBusServer:
        server = MCPBusServer(client_type=client_type, config_path=str(self.config), scope_key=scope)
        server.repo = "steamicc"
        self.call(server, "bus_register", name=name)
        return server

    def result(self, server: MCPBusServer, tool: str, **arguments: Any) -> dict[str, Any]:
        params = {"name": tool, "arguments": arguments}
        response = server.handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params})
        assert response is not None
        return dict(response["result"])

    def call(self, server: MCPBusServer, tool: str, **arguments: Any) -> str:
        result = self.result(server, tool, **arguments)
        text = str(result["content"][0]["text"])
        self.assertFalse(result.get("isError", False), text)
        return text

    def refused(self, server: MCPBusServer, tool: str, **arguments: Any) -> str:
        result = self.result(server, tool, **arguments)
        self.assertTrue(result.get("isError"))
        return str(result["content"][0]["text"])

    def test_tools_are_listed(self) -> None:
        response = self.a.handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
        assert response is not None
        names = {t["name"] for t in response["result"]["tools"]}
        self.assertLessEqual({"bus_list_topics", "bus_join_topic", "bus_leave_topic"}, names)

    def test_join_unknown_then_create(self) -> None:
        self.assertEqual(
            self.refused(self.a, "bus_join_topic", topic="wki"),
            "Unknown topic #wki. Existing topics: #steamicc. Join one of them, or set create=true.",
        )
        self.assertEqual(self.call(self.a, "bus_join_topic", topic="wiki", create=True), "You now follow: #wiki.")
        self.assertEqual(self.call(self.a, "bus_leave_topic", topic="wiki"), "You follow no topic.")
        self.assertIn("required", self.refused(self.a, "bus_join_topic"))

    def test_send_to_unknown_topic(self) -> None:
        self.assertEqual(
            self.refused(self.a, "bus_send_message", to="#wki", body="x"),
            "Unknown topic #wki. Existing topics: #steamicc. Use one of them, or create yours with bus_join_topic.",
        )

    def test_list_topics(self) -> None:
        self.call(self.b, "bus_join_topic", topic="wiki", create=True)
        self.assertEqual(self.call(self.a, "bus_list_topics"), "- #steamicc: `claude@h:a` (you)\n- #wiki: `codex@h:b`")
        self.assertIn("#wiki", self.call(self.a, "bus_list_agents"))

    def test_request_to_topic_round_trip(self) -> None:
        c = self.mcp("claude", "scope-c", "claude@h:c")
        self.call(self.a, "bus_send_message", to="#steamicc", body="Is the board free?", expects_reply="everyone")
        self.assertIn("[Every recipient must reply: use reply_to=1.]", self.call(self.b, "bus_check_inbox"))
        self.call(self.b, "bus_send_message", to="claude@h:a", body="free", reply_to=1)
        self.assertIn("[waiting: 1/2 answered]", self.call(self.a, "bus_history", topic="steamicc"))
        self.call(c, "bus_send_message", to="claude@h:a", body="asking", reply_to=1, awaiting_user=True)
        self.assertIn("[waiting for a user's approval: 1/2 answered]", self.call(self.a, "bus_history"))
        self.call(c, "bus_send_message", to="claude@h:a", body="free", reply_to=1)
        self.assertIn("[answered]", self.call(self.a, "bus_history"))

    def test_boolean_expects_reply(self) -> None:
        for value, stored in ((True, "one"), (False, ""), ("no", ""), ("one", "one"), (None, "")):
            self.call(self.a, "bus_send_message", to="codex@h:b", body="x", expects_reply=value)
            self.assertEqual(self.db.list_messages()[-1]["expects_reply"], stored)
        self.refused(self.a, "bus_send_message", to="codex@h:b", body="x", expects_reply="maybe")

    def test_rename_keeps_topic(self) -> None:
        self.call(self.a, "bus_join_topic", topic="wiki", create=True)
        answer = self.call(self.a, "bus_register", name="claude@h:docs")
        self.assertIn("Topics: #wiki. Use bus_join_topic to follow the topic you work on.", answer)
        self.assertIn("- #wiki: `claude@h:docs` (you)", self.call(self.a, "bus_list_topics"))

    def test_waiting_for_one_agent_keeps_the_messages_of_others(self) -> None:
        self.db.send_message("other", "claude@h:a", "from another agent")
        text = self.call(self.a, "bus_wait_for_message", from_agent="codex@h:b", timeout_seconds=1)
        self.assertNotIn("from another agent", text)
        self.assertIn("1 unread message(s) from other agents: use bus_check_inbox.", text)
        self.assertIn("from another agent", self.call(self.a, "bus_check_inbox"))

    def test_waiting_for_one_agent_returns_its_message_once(self) -> None:
        self.db.send_message("other", "claude@h:a", "from another agent")
        self.db.send_message("codex@h:b", "claude@h:a", "expected")
        text = self.call(self.a, "bus_wait_for_message", from_agent="codex@h:b", timeout_seconds=1)
        self.assertIn("expected", text)
        self.assertIn("from another agent", text)
        self.assertIn("No unread messages", self.call(self.a, "bus_check_inbox"))

    def test_inbox_reports_missed_messages(self) -> None:
        self.execute("UPDATE agents SET last_seen = ? WHERE agent_id = 'codex@h:b'", time.time() - 25 * 3600)
        self.call(self.a, "bus_send_message", to="#steamicc", body="x")
        self.assertIn("You missed 1 message(s) in #steamicc", self.call(self.b, "bus_check_inbox"))
        self.assertIn("### #1 from", self.call(self.b, "bus_history", topic="#steamicc"))


class ReviewFindingsTest(TopicServerTestCase):
    """Defects found by the review of the branch: sessions confused, messages or notices lost."""

    def setUp(self) -> None:
        super().setUp()
        for agent_id in ("a", "b", "c"):
            self.session(agent_id, f"s-{agent_id}", repo="wiki")

    def send(self, from_agent: str, to_agent: str, **options: Any) -> int:
        return int(self.db.send_message(from_agent, to_agent, "text", **options)["id"])

    def status(self, message_id: int) -> dict[str, Any]:
        return next(m["status"] for m in self.db.list_messages(limit=200) if m["id"] == message_id)

    def away(self, agent_id: str) -> None:
        self.execute("UPDATE agents SET last_seen = ? WHERE agent_id = ?", time.time() - 25 * 3600, agent_id)

    def test_name_of_an_active_session_cannot_be_taken(self) -> None:
        with self.assertRaisesRegex(ValueError, "`b` is used by another active session"):
            self.db.register_agent("b", previous_id="a")
        with self.assertRaisesRegex(AgentBusError, "used by another active session"):
            self.bus.register_agent("b", previous_id="new")
        self.assertEqual(self.members("wiki"), ["a", "b", "c"])
        self.db.register_agent("a2", previous_id="a")
        self.db.register_agent("a", previous_id="a2")  # back to its own name

    def test_refused_name_is_not_saved(self) -> None:
        server = MCPBusServer(client_type="claude", config_path=str(self.config), scope_key="scope")
        before = server.agent_id
        params = {"name": "bus_register", "arguments": {"name": "b"}}
        response = server.handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params})
        assert response is not None
        self.assertTrue(response["result"]["isError"])
        listed = server.handle_request({"id": 2, "method": "tools/call", "params": {"name": "bus_list_agents"}})
        assert listed is not None
        self.assertIn(f"Your ID: `{before}`", listed["result"]["content"][0]["text"])

    def test_taking_the_name_of_a_gone_session_does_not_answer_for_it(self) -> None:
        q = self.send("c", "#wiki", expects_reply="everyone")
        self.execute("UPDATE agents SET last_seen = ? WHERE agent_id = 'b'", time.time() - 25 * 3600)
        self.db.register_agent("b", previous_id="a")
        self.assertEqual(len(self.db.fetch_inbox("b")), 1)
        self.assertEqual((self.status(q)["read"], self.status(q)["total"]), (1, 2))
        self.send("b", "c", reply_to=q)
        self.assertEqual((self.status(q)["state"], self.status(q)["answered"]), ("waiting", 1))

    def test_direct_message_follows_a_rename(self) -> None:
        q = self.send("b", "a", expects_reply="one")
        self.db.register_agent("a2", previous_id="a")
        late = self.send("b", "a")  # the sender still uses the old name
        self.assertEqual([m["id"] for m in self.db.fetch_inbox("a2")], [q, late])
        self.assertEqual(self.db.fetch_inbox("a") + self.db.fetch_inbox("a2"), [])
        self.assertEqual(self.status(q)["state"], "waiting")

    def test_broadcast_follows_a_rename(self) -> None:
        self.send("b", "all")
        self.db.register_agent("a2", previous_id="a")
        self.assertEqual(self.bodies("a2"), ["text"])
        self.assertEqual(self.bodies("a2") + self.bodies("a"), [])

    def test_returning_session_does_not_inherit_from_the_one_that_took_its_name(self) -> None:
        self.away("b")
        self.db.register_agent("b", previous_id="a")
        self.db.join_topic("b", "cours", create=True)
        self.send("c", "#cours")
        self.session("b", "s-b", repo="wiki")  # the first session is back, under the same name
        self.assertEqual(self.topics("b"), ["wiki"])
        self.assertEqual(self.topics("a"), ["cours"])
        self.assertEqual((self.bodies("b"), self.bodies("a")), ([], ["text"]))

    def test_direct_message_sent_before_first_contact_follows_a_rename(self) -> None:
        self.send("b", "new")
        self.session("new", "s-new", repo="")
        self.db.register_agent("new2", previous_id="new")
        self.assertEqual(self.bodies("new2"), ["text"])

    def test_direct_wake_after_a_rename_uses_the_new_name(self) -> None:
        self.session("claude@h:1", "s1", status="idle")
        self.send("b", "claude@h:1", wake=True)
        self.db.register_agent("claude@h:docs", "claude", "h", status="idle", previous_id="claude@h:1")
        pending = self.db.fetch_wake_pending("h", grace_seconds=0.0)
        self.assertEqual([p["agent"]["agent_id"] for p in pending], ["claude@h:docs"])
        self.db.claim_messages("claude@h:docs", [pending[0]["messages"][0]["id"]])
        self.assertEqual(self.db.fetch_wake_pending("h", grace_seconds=0.0), [])

    def test_reply_sent_before_the_request_does_not_answer_it(self) -> None:
        first = self.send("b", "a", reply_to=2)
        q = self.send("a", "b", expects_reply="one")
        self.assertEqual((first, q), (1, 2))
        self.assertEqual(self.status(q)["state"], "unread")

    def test_reply_sent_to_someone_else_does_not_answer(self) -> None:
        q = self.send("a", "b", expects_reply="one")
        self.send("b", "c", reply_to=q)
        self.assertEqual(self.status(q)["state"], "unread")
        self.send("b", "#wiki", reply_to=q)  # the asker follows the topic, and receives it
        self.assertEqual(self.status(q)["state"], "answered")

    def test_missed_notice_waits_for_a_client_that_shows_it(self) -> None:
        self.away("b")
        self.send("a", "#wiki")
        self.bus.set_status("b", "idle")
        self.bus._request("GET", "/api/inbox", params={"agent_id": "b"})  # ignores the notice, like a 1.1.3 client
        self.db.register_agent("b2", previous_id="b")
        self.assertEqual(self.bus.look_at_messages("b2")["missed"], {"wiki": 1})
        self.assertEqual(self.bus.take_messages("b2")["missed"], {"wiki": 1})
        self.assertNotIn("missed", self.bus.take_messages("b2"))

    def unread(self, agent_id: str) -> list[int]:
        return [m["id"] for m in self.db.fetch_inbox(agent_id, mark_read=False)]

    def away_with_everything_to_read(self) -> int:
        """Leave `b` with a missed notice, a message and a note of a background turn."""
        self.away("b")
        self.send("a", "#wiki")
        self.bus.set_status("b", "idle")
        direct = self.send("a", "b")
        self.bus.record_wake_note("b", [{"id": 1, "from_agent": "a", "subject": "s", "body": "x"}], time.time())
        return direct

    def test_offered_messages_stay_unread_but_notices_are_given_once(self) -> None:
        direct = self.away_with_everything_to_read()
        offered = self.bus.offer_messages("b", wake_notes=True)
        self.assertEqual(([m["id"] for m in offered["messages"]], offered["missed"]), ([direct], {"wiki": 1}))
        self.assertEqual(len(offered["wake_notes"]), 1)
        again = self.bus.offer_messages("b", wake_notes=True)
        self.assertEqual(([m["id"] for m in again["messages"]], again["wake_notes"]), ([direct], []))
        self.assertNotIn("missed", again)

    def test_a_sign_of_life_or_a_look_takes_nothing(self) -> None:
        direct = self.away_with_everything_to_read()
        self.bus.give_sign_of_life("b")
        self.bus.look_at_messages("b")
        self.assertEqual(self.unread("b"), [direct])
        taken = self.bus.take_messages("b", wake_notes=True)
        self.assertEqual((taken["missed"], len(taken["wake_notes"])), ({"wiki": 1}, 1))
        self.assertEqual(self.unread("b"), [])

    def test_missed_notice_goes_to_one_of_two_simultaneous_readers(self) -> None:
        self.away("b")
        self.send("a", "#wiki")
        with ThreadPoolExecutor(8) as pool:
            inboxes = list(pool.map(lambda _: self.bus.take_messages("b"), range(8)))
        self.assertEqual([i["missed"] for i in inboxes if "missed" in i], [{"wiki": 1}])


if __name__ == "__main__":
    unittest.main()
