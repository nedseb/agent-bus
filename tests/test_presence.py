"""Whether a session is open: signs of life of its client, and what they change."""

from __future__ import annotations

import io
import threading
import unittest
from typing import Any
from unittest import mock

from agent_bus import presence
from agent_bus.client import AgentBusClient, AgentBusError
from agent_bus.hook import run_hook
from agent_bus.mcp_server import MCPBusServer
from tests import test_topics
from tests.sessions import SessionServer
from tests.test_lifetime import HOUR, A, B, LifetimeTest

MINUTE = 60.0
X, Y = "codex@h:xxxxxxxx", "codex@h:yyyyyyyy"
WINDOW, OTHER = "h/claude/pid_1_10", "h/claude/pid_2_20"
PROGRAM = "h/codex/pid_3_30"


class PresenceTest(LifetimeTest):
    def meet(self, name: str, process: str, status: str = "") -> None:
        """Record a contact that says which process it comes from."""
        client = name.partition("@")[0]
        session = {"session_id": name.rpartition(":")[2]}
        self.db.touch_agent(name, client, "h", "wiki", session, status=status, process=process)

    def wait(self, seconds: float, *alive: str) -> None:
        """Let time pass, while some processes give signs of life."""
        end = self.now + seconds
        while self.now < end:
            self.now = min(end, self.now + presence.SIGN_SECONDS)
            for process in alive:
                self.db.sign_of_life(process)

    def activity(self, name: str) -> str:
        key = name.rpartition(":")[2]
        with self.db.reading() as conn:
            open_now = presence.read(conn, self.now)
            row = conn.execute("SELECT * FROM agents WHERE session_key = ?", (key,)).fetchone()
        return open_now.state(row).activity


class OpenSessionTest(PresenceTest):
    def test_claude_at_rest_for_hours(self) -> None:
        self.meet(A, WINDOW, "idle")
        self.wait(3 * HOUR, WINDOW)
        self.assertEqual(self.activity(A), "idle")
        (agent,) = [a for a in self.db.list_agents(online_only=True) if a["agent_id"] == A]
        self.assertEqual((agent["state"], agent["online"]), ("idle", True))
        self.assertEqual(self.now - agent["last_seen"], 3 * HOUR)

    def test_window_closed(self) -> None:
        self.meet(A, WINDOW, "idle")
        self.wait(10 * MINUTE, WINDOW)
        self.wait(90)
        self.assertEqual(self.activity(A), "idle", "two signs can be lost")
        self.wait(30)
        self.assertEqual(self.activity(A), "offline")

    def test_window_closed_just_after_a_contact(self) -> None:
        self.wait(30, WINDOW)
        self.now += 20
        self.meet(A, WINDOW, "idle")
        self.wait(2 * MINUTE)
        self.assertEqual(self.activity(A), "offline")

    def test_hooks_work_and_not_the_tool_server(self) -> None:
        self.meet(A, WINDOW, "idle")
        self.wait(MINUTE, WINDOW)
        self.now += HOUR
        self.meet(A, WINDOW, "idle")
        self.assertEqual(self.activity(A), "idle")
        self.now += 14 * MINUTE
        self.assertEqual(self.activity(A), "idle")
        self.now += 2 * MINUTE
        self.assertEqual(self.activity(A), "offline")

    def test_client_without_signs(self) -> None:
        self.meet(A, WINDOW, "idle")
        self.now += 14 * MINUTE
        self.assertEqual(self.activity(A), "idle")
        self.now += 2 * MINUTE
        self.assertEqual(self.activity(A), "offline")

    def test_clear_closes_the_old_conversation_at_once(self) -> None:
        self.meet(A, WINDOW, "idle")
        self.wait(MINUTE, WINDOW)
        self.db.link_session(WINDOW, "new-conversation")
        self.now += 1
        self.contact(A)  # its watcher has not stopped yet
        self.assertEqual(self.activity(A), "offline")
        with self.db.reading() as conn:
            self.assertIsNone(conn.execute("SELECT 1 FROM agents WHERE session_key = 'new-conversation'").fetchone())

    def test_resumed_where_nothing_gives_signs(self) -> None:
        self.meet(A, WINDOW, "idle")
        self.wait(MINUTE, WINDOW)
        self.db.link_session(WINDOW, "new-conversation")
        self.wait(HOUR, WINDOW)
        self.meet(A, OTHER, "idle")
        self.assertEqual(self.activity(A), "idle")

    def test_two_windows_on_one_conversation(self) -> None:
        self.meet(A, WINDOW, "idle")
        self.meet(A, OTHER, "idle")
        self.wait(HOUR, WINDOW, OTHER)
        self.db.link_session(OTHER, "new-conversation")
        self.assertEqual(self.activity(A), "idle")

    def test_wake_in_the_background_beside_an_open_window(self) -> None:
        self.meet(A, WINDOW, "idle")
        self.wait(HOUR, WINDOW)
        self.meet(A, OTHER, "idle")
        self.wait(HOUR, WINDOW)
        self.assertEqual(self.activity(A), "idle")

    def test_computer_that_slept(self) -> None:
        self.meet(A, WINDOW, "idle")
        self.wait(MINUTE, WINDOW)
        self.now += 10 * HOUR
        self.assertEqual(self.activity(A), "offline")
        self.db.sign_of_life(WINDOW)
        self.assertEqual(self.activity(A), "idle")

    def test_long_silent_at_work(self) -> None:
        self.meet(A, WINDOW, "busy")
        self.wait(14 * MINUTE, WINDOW)
        self.assertEqual(self.activity(A), "working")
        self.wait(6 * MINUTE, WINDOW)
        self.assertEqual(self.activity(A), "unreported")

    def test_sign_is_not_a_contact(self) -> None:
        self.meet(A, WINDOW, "busy")
        number = self.send(B, A, wake=True)
        self.wait(14 * MINUTE, WINDOW)
        self.assertEqual(self.woken(A), [])
        self.wait(2 * MINUTE, WINDOW)
        self.assertEqual(self.woken(A), [number])
        self.assertEqual(self.db.fetch_inbox(A)[0]["id"], number)


class OpenClientTest(PresenceTest):
    def test_two_conversations_of_one_program(self) -> None:
        for name in (X, Y):
            self.meet(name, PROGRAM, "idle")
        self.wait(14 * MINUTE, PROGRAM)
        self.assertEqual(self.activity(X), "idle")
        self.wait(HOUR, PROGRAM)
        self.assertEqual([self.activity(X), self.activity(Y)], ["client_open"] * 2)
        (agent,) = [a for a in self.db.list_agents() if a["agent_id"] == X]
        self.assertEqual((agent["state"], agent["online"]), ("client_open", False))
        self.wait(2 * MINUTE)
        self.assertEqual(self.activity(X), "offline")

    def test_its_watcher_says_that_one_is_open(self) -> None:
        name = "antigravity@h:xxxxxxxx"
        self.meet(name, "h/antigravity/pid_4_40", "idle")
        self.wait(HOUR, "h/antigravity/pid_4_40")
        self.db.touch_agent(name, metadata_update={"watching_at": self.now})
        self.assertEqual(self.activity(name), "watching")

    def test_open_client_is_not_enough_after_a_day(self) -> None:
        self.meet(X, PROGRAM, "idle")
        self.wait(25 * HOUR, PROGRAM)
        self.contact(A)
        self.assertNotIn(X, [a["agent_id"] for a in self.db.list_agents()])
        with self.assertRaisesRegex(ValueError, "absent"):
            self.send(A, X)


class AbsenceTest(PresenceTest):
    def test_open_session_is_never_absent(self) -> None:
        self.meet(A, WINDOW, "idle")
        self.wait(63 * HOUR, WINDOW)
        self.contact(B)
        self.assertIn(A, [a["agent_id"] for a in self.db.list_agents()])
        self.assertEqual(self.db.check_recipient_warning(A, B), "")
        direct, group = self.send(B, A), self.send(B, "#wiki")
        self.assertEqual([r["agent_id"] for r in self.db.list_messages(topic="wiki")[-1]["status"]["recipients"]], [A])
        self.meet(A, WINDOW, "busy")
        self.assertEqual([m["id"] for m in self.db.fetch_inbox(A)], [direct, group])
        self.assertEqual(self.db.take_missed(A), {})

    def test_the_page_and_the_wake_service_agree(self) -> None:
        self.meet(A, WINDOW, "idle")
        self.wait(25 * HOUR, WINDOW)
        self.contact(B)
        self.send(B, A, wake=True)
        self.assertEqual(self.woken(A), [])
        (session,) = [s for s in self.state(0)["sessions"] if s["id"] == A]
        self.assertEqual((session["state"], session["reachable"], session["wake"]), ("idle", True, ""))

    def test_open_session_is_not_forgotten(self) -> None:
        self.meet(A, WINDOW, "idle")
        self.wait(MINUTE, WINDOW)
        self.now += 31 * 24 * HOUR
        self.db.sign_of_life(WINDOW)
        self.db.erase(30)
        with self.db.reading() as conn:
            self.assertEqual([r["agent_id"] for r in conn.execute("SELECT agent_id FROM agents")], [A])

    def test_old_processes_are_forgotten(self) -> None:
        self.meet(A, WINDOW)
        self.db.sign_of_life(WINDOW)
        self.now += 31 * 24 * HOUR
        self.db.sign_of_life(OTHER)
        self.db.erase(0)
        with self.db.reading() as conn:
            self.assertEqual([r["process"] for r in conn.execute("SELECT process FROM client_processes")], [OTHER])
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM process_sessions").fetchone()[0], 0)


class ChannelTest(test_topics.TopicServerTestCase):
    """What the tool server and the hooks send."""

    def setUp(self) -> None:
        super().setUp()
        scope = mock.patch("agent_bus.presence.detect_ancestor_scope", return_value="pid_1_10")
        scope.start()
        self.addCleanup(scope.stop)
        for module in ("identity", "presence", "hook", "mcp_server"):
            host = mock.patch(f"agent_bus.{module}.short_hostname", return_value="h")
            host.start()
            self.addCleanup(host.stop)

    def rows(self, sql: str) -> list[Any]:
        with self.db.reading() as conn:
            return [tuple(row) for row in conn.execute(sql)]

    def links(self) -> list[tuple[str, str]]:
        return self.rows("SELECT process, session_key FROM process_sessions ORDER BY linked_at")

    def hook(self, event: str, session: str, **payload: Any) -> None:
        payload = {"hook_event_name": event, "session_id": session, "cwd": str(self.base), **payload}
        run_hook(payload, client_type="claude", config_path=str(self.config))

    def test_hooks_name_their_process(self) -> None:
        self.hook("SessionStart", "aaaaaaaa")
        self.assertEqual(self.links(), [(WINDOW, "aaaaaaaa")])
        self.assertEqual(self.rows("SELECT COUNT(*) FROM agents"), [(0,)])
        self.hook("UserPromptSubmit", "bbbbbbbb")
        self.hook("Stop", "cccccccc")
        self.assertEqual([key for _, key in self.links()], ["aaaaaaaa", "bbbbbbbb", "cccccccc"])
        self.hook("PostToolUse", "aaaaaaaa", agent_id="subagent")
        self.assertEqual([key for _, key in self.links()], ["aaaaaaaa", "bbbbbbbb", "cccccccc"])

    def test_tool_calls_name_their_process(self) -> None:
        server = SessionServer("claude", "aaaaaaaa", self.config)
        params = {"name": "bus_check_inbox", "arguments": {}}
        server.handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params})
        self.assertEqual(self.links(), [(WINDOW, "aaaaaaaa")])

    def test_the_short_list_says_what_it_leaves_out(self) -> None:
        """An agent chose a session of another folder, because the one of its own folder was left out."""
        self.hook("UserPromptSubmit", "aaaaaaaa")
        self.db.touch_agent("antigravity@h:bbbbbbbb", "antigravity", "h", "R105", {"session_id": "bbbbbbbb"})
        with self.db.transaction() as conn:
            conn.execute("UPDATE agents SET last_seen = last_seen - 20 * 60 WHERE session_key = 'bbbbbbbb'")
        server = SessionServer("claude", "aaaaaaaa", self.config)
        params = {"name": "bus_list_agents", "arguments": {"online_only": True}}
        reply = server.handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params})
        assert reply is not None
        text = reply["result"]["content"][0]["text"]
        self.assertNotIn("bbbbbbbb", text)
        self.assertIn("1 other session is left out", text)
        self.assertIn("online_only", text)
        params = {"name": "bus_list_agents", "arguments": {}}
        reply = server.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": params})
        assert reply is not None
        self.assertNotIn("left out", reply["result"]["content"][0]["text"])

    def test_the_short_list_is_empty_but_sessions_are_left_out(self) -> None:
        self.db.touch_agent("antigravity@h:bbbbbbbb", "antigravity", "h", "R105", {"session_id": "bbbbbbbb"})
        with self.db.transaction() as conn:
            conn.execute("UPDATE agents SET last_seen = last_seen - 20 * 60")
        server = MCPBusServer("claude", config_path=str(self.config))
        params = {"name": "bus_list_agents", "arguments": {"online_only": True}}
        reply = server.handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": params})
        assert reply is not None
        text = reply["result"]["content"][0]["text"]
        self.assertNotIn("No session is open or contacted", text)
        self.assertIn("No session is known to be open.", text)
        self.assertIn("1 other session is left out", text)

    def test_agents_are_told_how_to_choose_a_recipient(self) -> None:
        reply = SessionServer("claude", "aaaaaaaa", self.config).handle_request(
            {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
        )
        assert reply is not None
        (send,) = [tool for tool in reply["result"]["tools"] if tool["name"] == "bus_send_message"]
        self.assertIn("same folder or topic", send["inputSchema"]["properties"]["to"]["description"])

    def test_the_watcher_does_not_name_its_process(self) -> None:
        """It can still listen for the old conversation after `/clear`."""
        self.bus.watch_messages("claude@h:aaaaaaaa", client_type="claude", hostname="h", session_id="aaaaaaaa")
        self.assertEqual(self.links(), [])

    def test_the_tool_server_signs_while_it_runs(self) -> None:
        signed = threading.Event()

        class Input(io.StringIO):
            def __iter__(self) -> Any:
                signed.wait(5)
                return iter(())

        def sign(_: AgentBusClient, process: str) -> None:
            signs.append(process)
            signed.set()

        signs: list[str] = []
        server = MCPBusServer("claude", config_path=str(self.config))
        with mock.patch.object(AgentBusClient, "sign_of_life", sign), mock.patch("sys.stdin", Input()):
            server.serve_stdio()
        self.assertEqual(signs, [WINDOW])

    def test_signs_go_on_after_a_failure(self) -> None:
        stop, bus = mock.Mock(), mock.Mock()
        stop.wait.side_effect = [False, False, True]
        bus.sign_of_life.side_effect = [AgentBusError("stopped"), ValueError("unexpected"), None]
        presence.sign_regularly(bus, WINDOW, stop)
        self.assertEqual(bus.sign_of_life.mock_calls, [mock.call(WINDOW)] * 3)
        self.assertEqual(stop.wait.mock_calls, [mock.call(presence.SIGN_SECONDS)] * 3)

    def test_no_sign_when_the_process_is_not_found(self) -> None:
        with mock.patch("agent_bus.presence.detect_ancestor_scope", return_value=""):
            self.assertEqual(presence.client_process("claude"), "")
            with mock.patch.object(AgentBusClient, "sign_of_life") as sign:
                self.assertIsNone(presence.start_signs("claude", str(self.config)))
        sign.assert_not_called()

    def test_refused_sign(self) -> None:
        for process in ("", "x" * 300):
            with self.assertRaises(AgentBusError):
                self.bus.sign_of_life(process)


if __name__ == "__main__":
    unittest.main()
