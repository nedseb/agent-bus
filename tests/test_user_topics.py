"""The user places a session in a topic or removes it; its agent is told once, at its next turn."""

from __future__ import annotations

from typing import Any

from agent_bus.watch import watch_once
from tests.test_topics import HookTestCase, ToolsTestCase
from tests.test_user_writes import WritingTestCase
from tests.test_web import TOKEN, Reply

PLACED = (
    "[agent-bus] The user placed this session in #cours: it receives the messages to #cours, "
    "and only the user can take it out."
)
REMOVED = (
    "[agent-bus] The user removed this session from #wiki: it no longer receives the messages to #wiki, "
    "and only the user can put it back."
)


class TopicNoticeTest(HookTestCase):
    def place(self, topic: str, member: bool | None, agent_id: str = "") -> None:
        self.db.set_topic_by_user(agent_id or self.me, topic, member)

    def test_a_placed_session_is_told_once_at_its_next_turn(self) -> None:
        self.place("cours", True)
        self.assertEqual(self.hook(), PLACED)
        self.assertEqual(self.hook(), "")

    def test_a_removed_session_is_told_and_cannot_join_again(self) -> None:
        self.place("wiki", False)
        self.assertEqual(self.hook(), REMOVED)
        with self.assertRaisesRegex(ValueError, "The user removed this session from #wiki"):
            self.db.join_topic(self.me, "wiki")

    def test_a_change_undone_before_the_next_turn_tells_where_it_stands(self) -> None:
        self.place("cours", True)
        self.place("wiki", True)
        self.place("wiki", False)
        self.assertEqual(self.hook().splitlines(), [PLACED, REMOVED])

    def test_giving_the_choice_back_tells_nothing(self) -> None:
        self.place("cours", True)
        self.hook()
        self.place("cours", None)
        self.assertEqual(self.hook(), "")
        self.assertIn("cours", self.topics(self.me))

    def test_giving_the_choice_back_before_the_next_turn_tells_nothing(self) -> None:
        self.place("cours", True)
        self.place("cours", None)
        self.assertEqual(self.hook(), "")

    def test_the_notice_does_not_wake_the_session(self) -> None:
        self.place("cours", True)
        self.assertEqual(self.db.fetch_inbox(self.me, mark_read=False), [])
        missed: dict[str, int] = {}
        self.assertEqual(watch_once("claude", agent_id=self.me, client=self.bus, timeout_seconds=1, missed=missed), [])
        self.assertEqual(missed, {})
        self.assertEqual(self.hook(), PLACED)  # the watcher left it for the next turn

    def test_the_notice_follows_its_session_when_the_bus_learns_its_id(self) -> None:
        self.session("claude@h:docs")
        self.place("cours", True, "claude@h:docs")
        self.session("claude@h:docs", "s3")
        self.assertEqual(self.db.take_topic_notices("claude@h:docs"), {"cours": True})
        self.assertEqual(self.db.take_topic_notices("claude@h:docs"), {})

    def test_a_look_leaves_the_notice(self) -> None:
        self.place("cours", True)
        self.assertEqual(self.db.take_topic_notices(self.me, keep=True), {"cours": True})
        self.assertEqual(self.db.take_topic_notices(self.me), {"cours": True})

    def test_the_notice_is_erased_with_its_session(self) -> None:
        self.session("claude@h:old", "s4")
        self.place("cours", True, "claude@h:old")
        self.clock.advance(31 * 86400)
        self.session(self.me, "s1", repo="")
        self.db.erase(30)
        with self.db.reading() as conn:
            rows = conn.execute("SELECT session_key FROM topic_notices").fetchall()
        self.assertEqual(rows, [])


class TopicNoticeToolTest(ToolsTestCase):
    def test_the_inbox_tool_tells_it(self) -> None:
        self.db.set_topic_by_user("codex@h:b", "cours", True)
        text: Any = self.call(self.b, "bus_check_inbox")
        self.assertIn(PLACED, text)
        self.assertNotIn(PLACED, self.call(self.b, "bus_check_inbox"))


class TopicChoiceTest(WritingTestCase):
    """The page places a session in a topic, removes it, or gives the choice back to its agent."""

    def key(self, agent_id: str) -> str:
        return str(self.state(self.cookie)["agents"][agent_id]["session"])

    def choose(self, agent_id: str, topic: str, choice: object, **sent: Any) -> Reply:
        body = {"session": self.key(agent_id), "topic": topic, "choice": choice}
        return self.request("POST", "/web/topic", body, **{"cookie": self.cookie, **sent})

    def session_of(self, agent_id: str) -> dict[str, Any]:
        (found,) = [s for s in self.state(self.cookie)["sessions"] if s["id"] == agent_id]
        return dict(found)

    def test_the_page_says_which_of_the_three_applies(self) -> None:
        self.db.join_topic("codex@h:b", "cours", create=True)
        self.assertEqual(self.choose("codex@h:b", "steamicc", "member").status, 200)
        self.assertEqual(self.choose("codex@h:b", "wiki", "left").status, 200)
        found = self.session_of("codex@h:b")
        self.assertEqual(found["topics"], ["cours", "steamicc"])
        self.assertEqual(found["choices"], {"steamicc": "member", "wiki": "left"})
        self.assertEqual(self.choose("codex@h:b", "steamicc", "agent").status, 200)
        self.assertEqual(self.session_of("codex@h:b")["choices"], {"wiki": "left"})
        self.assertEqual(self.db.take_topic_notices("codex@h:b"), {"wiki": False}, "steamicc was given back")

    def test_the_agent_cannot_undo_it(self) -> None:
        self.choose("codex@h:b", "wiki", "left")
        with self.assertRaisesRegex(ValueError, "The user removed this session from #wiki"):
            self.db.join_topic("codex@h:b", "wiki")
        self.choose("codex@h:b", "wiki", "agent")
        self.assertEqual(self.db.join_topic("codex@h:b", "wiki"), ["wiki"])

    def test_a_placed_idle_session_is_not_woken(self) -> None:
        self.choose("codex@h:b", "cours", "member")
        self.assertEqual(self.execute("SELECT COUNT(*) FROM messages"), [(0,)])
        self.assertEqual(self.db.fetch_wake_pending(hostname="h"), [])

    def test_a_wrong_choice_is_refused(self) -> None:
        for topic, choice in (("wiki", "x"), ("wiki", None), ("all", "member"), ("", "member"), (3, "member")):
            with self.subTest(topic=topic, choice=choice):
                self.assertEqual(self.choose("codex@h:b", topic, choice).json, {"error": "bad_request"})
        body = {"session": "nobody", "topic": "wiki", "choice": "member"}
        self.assertEqual(self.request("POST", "/web/topic", body, cookie=self.cookie).status, 404)
        self.assertEqual(self.execute("SELECT COUNT(*) FROM topic_notices"), [(0,)])

    def test_only_the_signed_in_page_chooses(self) -> None:
        self.assertEqual(self.choose("codex@h:b", "wiki", "left", cookie="").status, 401)
        self.assertEqual(self.choose("codex@h:b", "wiki", "left", cookie="", token=TOKEN).status, 401)
        self.assertEqual(self.choose("codex@h:b", "wiki", "left", origin="http://evil.example").status, 403)
        self.assertEqual(self.execute("SELECT COUNT(*) FROM topic_notices"), [(0,)])

    def test_placing_a_session_keeps_the_topic_of_its_folder(self) -> None:
        self.assertEqual(self.session_of("codex@h:b")["topics"], ["wiki"])
        self.choose("codex@h:b", "cours", "member")
        self.assertEqual(self.session_of("codex@h:b")["topics"], ["cours", "wiki"])
