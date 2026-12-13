"""Tests for topics, requests and what agents read about them."""

from __future__ import annotations

import json
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from agent_bus.config import folder_name
from agent_bus.db import AgentBusDB
from agent_bus.topics import UnknownTopic, normalize_topic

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
        self.assertEqual(self.db.missed_messages("b"), {"wiki": 2})
        self.assertEqual(self.db.missed_messages("a"), {})
        self.db.touch_agent("b")
        self.assertEqual(self.db.missed_messages("b"), {})
        self.assertEqual(self.bodies("b"), [])
        self.assertEqual(len(self.db.list_messages(topic="wiki")), 2)

    def test_delivered_messages_are_not_missed(self) -> None:
        self.db.send_message("a", "#wiki", "before")
        self.absent("b", 25)
        self.db.send_message("a", "#wiki", "after")
        self.assertEqual(self.db.missed_messages("b"), {"wiki": 1})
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


if __name__ == "__main__":
    unittest.main()
