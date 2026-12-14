"""Which session a hook or a tool call belongs to, and the address that it has."""

from __future__ import annotations

import contextlib
import json
import os
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from agent_bus import watch
from agent_bus.address import SharedAddress, UnknownAddress, build_address
from agent_bus.client import AgentBusClient, AgentBusError
from agent_bus.config import load_config, short_hostname
from agent_bus.db import AgentBusDB
from agent_bus.hook import run_hook
from agent_bus.identity import record_conversation, session_address, window_conversation
from agent_bus.mcp_server import TOOLS, MCPBusServer
from agent_bus.server import AgentBusHTTPServer
from agent_bus.wake_text import build_wake_prompt
from tests.sessions import SessionServer

A = "aaaa1111-0000-4000-8000-000000000001"
B = "bbbb2222-0000-4000-8000-000000000002"
PROCESS = "pid_999999991_1"


class IdentityTestCase(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.db = AgentBusDB(self.dir / "bus.db")
        httpd = AgentBusHTTPServer(("127.0.0.1", 0), db=self.db, token="secret-token-of-the-tests")
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        self.config = self.dir / "config.json"
        url = f"http://127.0.0.1:{httpd.server_address[1]}"
        self.config.write_text(json.dumps({"url": url, "token": "secret-token-of-the-tests"}), encoding="utf-8")
        # The tests may themselves run in a session of one of the clients
        environment = mock.patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        for name in ("CLAUDE_CODE_SESSION_ID", "COPILOT_AGENT_SESSION_ID", "AGENT_BUS_SCOPE", "AGENT_BUS_AGENT_ID"):
            os.environ.pop(name, None)

    def server(self, client: str) -> MCPBusServer:
        return MCPBusServer(client, config_path=str(self.config))

    def hook(self, client: str, session: str, event: str = "PostToolUse", **more: Any) -> dict[str, Any]:
        payload = {"session_id": session, "hook_event_name": event, "cwd": str(self.dir), **more}
        return run_hook(payload, client, config_path=str(self.config), scope_key=PROCESS)

    def call(self, server: MCPBusServer, tool: str, meta: Any = None, **arguments: Any) -> str:
        params: dict[str, Any] = {"name": tool, "arguments": arguments}
        if meta is not None:
            params["_meta"] = meta
        reply = server.handle_request({"id": 1, "method": "tools/call", "params": params})
        assert reply is not None
        return "\n".join(part["text"] for part in reply["result"]["content"])

    def address(self, server: MCPBusServer, meta: Any = None, **arguments: Any) -> str:
        """The address of the session that calls, as the agent reads it; "" when it is refused."""
        text = self.call(server, "bus_register", meta, **arguments)
        return text.split("`")[1] if text.startswith("Registered") else ""

    def agents(self) -> dict[str, dict[str, Any]]:
        return {a["agent_id"]: a for a in self.db.list_agents()}

    def send(self, to: str, body: str = "hello", reply_to: int | None = None) -> dict[str, Any]:
        return self.db.send_message("someone@x", to, body, reply_to=reply_to)

    def age(self, seconds: float) -> None:
        self.execute("UPDATE agents SET last_seen = last_seen - ?", seconds)

    def execute(self, sql: str, *values: object) -> list[Any]:
        conn = sqlite3.connect(self.dir / "bus.db")
        with conn:
            rows = conn.execute(sql, values).fetchall()
        conn.close()
        return rows


class CallerTest(IdentityTestCase):
    """The conversation that calls a tool, when several share one process."""

    def test_the_call_names_its_conversation(self) -> None:
        root = {"antigravity.google/root_conversation_id": A, "antigravity.google/conversation_id": "cccc3333-0000"}
        markers: list[tuple[str, dict[str, str]]] = [
            ("codex", {"sessionId": A, "threadId": "cccc3333-0000"}),
            ("codex", {"threadId": A}),
            ("antigravity", root),
            ("antigravity", {"antigravity.google/conversation_id": A}),
            ("opencode", {"ai.opencode/sessionID": A}),
        ]
        for client, meta in markers:
            with self.subTest(client=client, meta=meta):
                self.hook(client, A)
                self.hook(client, B)  # the last hook of the process
                self.assertEqual(self.address(self.server(client), meta), session_address(client, A))

    def test_a_message_comes_from_its_conversation(self) -> None:
        self.hook("codex", B)
        self.hook("claude", A)
        to = session_address("claude", A)
        text = self.call(self.server("codex"), "bus_send_message", {"sessionId": A}, to=to, body="hello")
        self.assertIn(f"from `{session_address('codex', A)}`", text)

    def test_an_unknown_caller_is_refused(self) -> None:
        self.hook("codex", A)
        server = self.server("codex")
        self.address(server, {"sessionId": A})  # the call before was right
        for meta in (
            None,
            {"ai.opencode/sessionID": B},
            {"sessionId": 12},
            {"sessionId": " "},
            {"sessionId": "x" * 500},
            [],
        ):
            for tool in {tool["name"] for tool in TOOLS} - {"bus_list_agents", "bus_list_topics"}:
                with self.subTest(meta=meta, tool=tool):
                    arguments = {
                        "to": "all",
                        "body": "x",
                        "topic": "x",
                        "create": True,
                        "question": "x",
                        "timeout_seconds": 1,
                    }
                    self.assertIn("did not say which conversation calls", self.call(server, tool, meta, **arguments))
        self.assertEqual(self.execute("SELECT * FROM messages"), [])
        self.assertEqual(list(self.agents()), [session_address("codex", A)])

    def test_an_unknown_caller_lists_the_sessions(self) -> None:
        self.hook("codex", A)
        text = self.call(self.server("codex"), "bus_list_agents")
        self.assertIn(f"- `{session_address('codex', A)}`", text)
        self.assertNotIn("Your ID", text)
        self.assertNotIn("did not say", self.call(self.server("codex"), "bus_list_topics"))
        text = self.call(self.server("codex"), "bus_list_agents", {"sessionId": A})
        self.assertIn(f"Your ID: `{session_address('codex', A)}`", text)

    def test_claude_without_its_hook_is_told_what_to_do(self) -> None:
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": A}):  # wrong after /clear
            text = self.call(self.server("claude"), "bus_check_inbox")
        self.assertIn("run the installer of agent-bus again", text)
        self.assertEqual(self.agents(), {})

    def test_claude_after_clear(self) -> None:
        server = self.server("claude")
        for session in (A, B, A):
            with self.subTest(session=session):
                self.assertEqual(self.address(server, conversation=session), session_address("claude", session))

    def test_each_copilot_gives_its_conversation_to_its_server(self) -> None:
        for client in ("copilot-cli", "copilot-vscode"):
            server = self.server(client)
            self.hook(client, B)  # another chat of the same window works at the same time
            for session in (A, B):
                with self.subTest(client=client), mock.patch.dict(os.environ, {"COPILOT_AGENT_SESSION_ID": session}):
                    self.assertEqual(self.address(server), session_address(client, session))

    def test_a_client_started_from_claude_is_not_this_claude_session(self) -> None:
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": A}):
            for client in ("codex", "copilot-cli", "antigravity", "opencode"):
                with self.subTest(client=client):
                    self.assertEqual(self.address(self.server(client)), "")

    def test_a_tool_call_tells_the_bus_its_conversation(self) -> None:
        self.call(self.server("codex"), "bus_check_inbox", {"sessionId": A})
        self.assertEqual(self.agents()[session_address("codex", A)]["metadata"]["session_id"], A)


class ConversationArgumentTest(IdentityTestCase):
    """Claude Code gets its identifier at the start, to write it in its calls itself."""

    def test_the_agent_learns_its_conversation(self) -> None:
        for source in ("startup", "clear", "resume", "compact"):
            with self.subTest(source=source):
                output = self.hook("claude", A, event="SessionStart", source=source)["hookSpecificOutput"]
                self.assertEqual(output["hookEventName"], "SessionStart")
                self.assertIn(f'conversation="{A}"', output["additionalContext"])
        self.assertEqual(self.hook("codex", A, event="SessionStart"), {})

    def test_a_subagent_is_not_told(self) -> None:
        self.assertEqual(self.hook("claude", A, event="SessionStart", agent_id="a1"), {})

    def test_only_the_tools_of_claude_ask_for_it(self) -> None:
        for client, asked in (("claude", True), ("codex", False), ("copilot-cli", False)):
            with self.subTest(client=client):
                reply = self.server(client).handle_request({"id": 1, "method": "tools/list"})
                assert reply is not None
                schemas = [tool["inputSchema"] for tool in reply["result"]["tools"]]
                self.assertEqual(len(schemas), len(TOOLS))
                self.assertEqual({"conversation" in s["properties"] for s in schemas}, {asked})
                self.assertFalse(any("conversation" in s.get("required", []) for s in schemas))


class CallHookTest(unittest.TestCase):
    """The program that Claude Code runs before each call."""

    def run_hook(self, text: str) -> str:
        program = Path(__file__).resolve().parent.parent / "bin" / "agent-bus-call-hook"
        done = subprocess.run([sys.executable, str(program)], input=text, capture_output=True, text=True, check=False)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        return done.stdout

    def test_it_adds_the_conversation_to_the_arguments(self) -> None:
        for given, arguments in (({"to": "all"}, {"to": "all"}), ({"conversation": B}, {}), (None, {})):
            with self.subTest(given=given):
                output = json.loads(self.run_hook(json.dumps({"session_id": A, "tool_input": given})))
                expected = {"hookEventName": "PreToolUse", "updatedInput": {**arguments, "conversation": A}}
                self.assertEqual(output, {"hookSpecificOutput": expected})  # and no decision on the call

    def test_it_leaves_a_right_call_unchanged(self) -> None:
        """In auto mode, Claude Code refuses a call that a hook changed after its review."""
        call = {"session_id": A, "tool_input": {"to": "all", "conversation": A}}
        self.assertEqual(self.run_hook(json.dumps(call)), "")

    def test_it_says_nothing_when_it_does_not_understand(self) -> None:
        for text in ("", "{", "[]", "null", "{}", '{"session_id": "x", "tool_input": 3}'):
            with self.subTest(text=text):
                self.assertEqual(self.run_hook(text), "")

    def test_it_loads_nothing_else_of_the_package(self) -> None:
        code = "import sys, agent_bus.call_hook; print([m for m in sys.modules if m.startswith('agent_bus')])"
        root = Path(__file__).resolve().parent.parent
        done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True, cwd=root)
        self.assertEqual(done.stdout.strip(), "['agent_bus', 'agent_bus.call_hook']")


class AddressTest(IdentityTestCase):
    def test_it_is_the_same_after_the_bus_forgot_the_session(self) -> None:
        self.hook("codex", A)
        (before,) = self.agents()
        self.execute("DELETE FROM agents")
        self.hook("codex", A)
        self.assertEqual(list(self.agents()), [before])

    def test_it_cannot_be_chosen(self) -> None:
        server = self.server("codex")
        text = self.call(server, "bus_register", {"sessionId": A}, name="reviewer", repo="wiki", task="Links")
        self.assertIn("Addresses cannot be chosen", text)
        with mock.patch.dict(os.environ, {"AGENT_BUS_AGENT_ID": "fixed"}):
            self.hook("codex", A)
        (agent,) = self.db.list_agents()
        self.assertEqual((agent["agent_id"], agent["task"]), (session_address("codex", A), "Links"))
        self.assertNotIn("Addresses cannot", self.call(server, "bus_register", {"sessionId": A}))

    def test_a_route_cannot_choose_it_either(self) -> None:
        client = AgentBusClient(config_path=str(self.config))
        client.session_id = A
        agent = client.register_agent("reviewer", "codex", "h", "wiki", "", "active")
        self.assertEqual(agent["agent_id"], build_address("codex", "h", A))

    def test_an_unknown_one_is_refused_and_nothing_is_kept(self) -> None:
        with self.assertRaisesRegex(UnknownAddress, "No session has the address"):
            self.send(session_address("codex", A))
        self.assertEqual(self.hook("codex", A), {})
        text = self.call(self.server("codex"), "bus_send_message", {"sessionId": A}, to="codex@x:nobody00", body="x")
        self.assertIn("No session has the address `codex@x:nobody00`", text)
        self.assertIn("bus_list_agents", text)
        self.assertEqual(self.execute("SELECT * FROM messages"), [])


class SharedAddressTest(IdentityTestCase):
    """Two conversations of Claude Code whose identifiers start with the same eight characters."""

    ONE, TWO = "aaaa1111-0000-4000-8000-000000000001", "aaaa1111-0000-5000-8000-000000000002"

    def setUp(self) -> None:
        super().setUp()
        for session in (self.ONE, self.TWO):
            self.hook("claude", session)
        self.shared = session_address("claude", self.ONE)

    def test_nothing_is_sent_and_longer_addresses_work(self) -> None:
        client = AgentBusClient(config_path=str(self.config))
        client.set_status("x", "idle", "claude", short_hostname(), "", {"session_id": self.TWO}, title="Login page")
        with self.assertRaises(SharedAddress) as refused:
            self.send(self.shared)
        self.assertEqual(self.execute("SELECT * FROM messages"), [])
        self.assertIn('"Login page"', str(refused.exception))
        self.assertIn(f"[{self.dir.name}]", str(refused.exception))
        longer = [line.split("`")[1] for line in str(refused.exception).splitlines()[1:]]
        self.assertEqual(len(set(longer)), 2)
        for address in longer:
            self.send(address, f"to {address}")
        received = [json.dumps(self.hook("claude", session)) for session in (self.ONE, self.TWO)]
        for address in longer:
            self.assertEqual(sum(f"to {address}" in text for text in received), 1)
        self.assertTrue(all("to claude" in text for text in received))

    def test_a_reply_goes_to_the_author(self) -> None:
        for session in (self.ONE, self.TWO):
            with self.subTest(session=session):
                server = SessionServer("claude", session, self.config)
                self.db.register_agent("someone@x", "claude", "x")
                self.call(server, "bus_send_message", to="someone@x", body="question")
                (question,) = self.db.fetch_inbox("someone@x")
                self.send(self.shared, "the answer", reply_to=question["id"])
                other = self.TWO if session == self.ONE else self.ONE
                self.assertNotIn("the answer", json.dumps(self.hook("claude", other)))
                self.assertIn("the answer", json.dumps(self.hook("claude", session)))

    def test_only_active_sessions_are_proposed(self) -> None:
        self.age(2 * 86400)
        for session in (f"{self.ONE}-b", f"{self.TWO}-c"):
            self.hook("claude", session)
        with self.assertRaises(SharedAddress) as refused:
            self.send(self.shared)
        self.assertEqual(len(str(refused.exception).splitlines()), 3)

    def test_an_absent_session_does_not_count(self) -> None:
        self.age(2 * 86400)
        self.hook("claude", self.ONE)
        self.send(self.shared, "hello")
        self.assertIn("hello", json.dumps(self.hook("claude", self.ONE)))


class UpdateTest(IdentityTestCase):
    """Codex gives identifiers ordered by time: their first characters change every 65 seconds only."""

    FIRST = "01a27120-aec5-7b40-bcce-8c7a1f85304a"
    SECOND = "01a27120-f001-7abc-9def-0123456789ab"  # 17 seconds later

    def old_name(self, name: str, client: str, session: str) -> None:
        """Make the session known under a name of the previous version."""
        self.db.touch_agent(name, client, "", metadata_update={"session_id": name})
        metadata = json.dumps({"session_id": session})
        self.execute(
            "UPDATE agents SET hostname = ?, metadata = ?, session_key = ? WHERE agent_id = ?",
            *(short_hostname(), metadata, session, name),
        )
        self.execute("UPDATE topic_members SET session_key = ? WHERE session_key = ?", session, name)

    def update(self) -> None:
        self.db = AgentBusDB(self.dir / "bus.db")

    def test_two_codex_conversations_of_the_same_minute(self) -> None:
        self.hook("codex", self.FIRST)
        self.hook("codex", self.SECOND)
        self.send(session_address("codex", self.FIRST), "for the first")
        self.assertNotIn("for the first", json.dumps(self.hook("codex", self.SECOND)))
        self.assertIn("for the first", json.dumps(self.hook("codex", self.FIRST)))

    def test_a_chosen_name_works_for_a_day(self) -> None:
        self.old_name("reviewer", "codex", self.FIRST)
        self.update()
        address = session_address("codex", self.FIRST)
        self.assertEqual(list(self.agents()), [address])
        self.assertEqual(self.send("reviewer")["to_agent"], address)
        self.assertIn("hello", json.dumps(self.hook("codex", self.FIRST)))
        self.execute("UPDATE agents SET last_seen = last_seen - 90000 WHERE agent_id = 'reviewer'")
        self.hook("codex", self.FIRST)  # its session is there, the name is over
        with self.assertRaises(UnknownAddress):
            self.send("reviewer")

    def test_a_session_keeps_what_it_has(self) -> None:
        self.old_name("reviewer", "codex", self.FIRST)
        self.db.join_topic("reviewer", "shared", create=True)
        self.send("reviewer", "before the update")
        self.send("all", "for everyone")
        self.update()
        self.send("#shared", "announcement")
        received = json.dumps(self.hook("codex", self.FIRST))
        self.assertIn("before the update", received)
        self.assertIn("for everyone", received)
        self.assertIn("announcement", received)
        self.assertEqual(self.agents()[session_address("codex", self.FIRST)]["topics"], ["shared"])

    def test_a_session_that_had_its_automatic_name_first(self) -> None:
        address = session_address("codex", self.FIRST)
        self.hook("codex", self.FIRST)
        self.age(100)
        self.old_name("reviewer", "codex", self.FIRST)
        self.execute("UPDATE agents SET task = 'Links', status = 'idle' WHERE agent_id = 'reviewer'")
        sent = {"id": 1, "from_agent": "a", "body": "x"}
        self.db.record_wake_note("reviewer", [sent], time.time() - 1)
        self.update()
        (agent,) = self.db.list_agents()
        self.assertEqual((agent["agent_id"], agent["task"], agent["status"]), (address, "Links", "idle"))
        self.assertIn("Background activity", json.dumps(self.hook("codex", self.FIRST)))

    def test_a_session_does_not_receive_its_own_announcement(self) -> None:
        self.old_name("reviewer", "codex", self.FIRST)
        self.db.send_message("reviewer", "all", "I release the board")
        self.update()
        self.assertEqual(self.hook("codex", self.FIRST), {})

    def test_a_session_learns_what_it_did_in_the_background_before_the_update(self) -> None:
        self.old_name("reviewer", "codex", self.FIRST)
        sent = self.send("reviewer", "before the update")
        self.db.record_wake_note("reviewer", [sent], time.time() - 1)
        self.update()
        self.assertIn("Background activity", json.dumps(self.hook("codex", self.FIRST)))

    def test_a_second_start_changes_nothing(self) -> None:
        self.old_name("reviewer", "codex", self.FIRST)
        self.old_name("claude@x:aaaa1111", "claude", A)
        self.update()
        before = self.execute("SELECT * FROM agents ORDER BY agent_id")
        self.update()
        self.assertEqual(self.execute("SELECT * FROM agents ORDER BY agent_id"), before)

    def test_tool_servers_started_before_the_update(self) -> None:
        """They do not say the conversation of each call, and can ask for a name."""
        self.old_name("reviewer", "codex", self.FIRST)
        self.update()
        address = session_address("codex", self.FIRST)
        self.send(address)
        client = AgentBusClient(config_path=str(self.config))
        self.assertEqual([m["body"] for m in client.take_messages("reviewer")["messages"]], ["hello"])
        body = {"agent_id": "editor", "client_type": "codex", "hostname": short_hostname(), "previous_id": "reviewer"}
        reply = client._request("POST", "/api/agents/register", body=body)
        self.assertEqual(reply["agent"]["agent_id"], address)
        self.assertEqual(list(self.agents()), [address])

    def test_a_wake_up_queued_before_the_update_is_acknowledged(self) -> None:
        for name in (f"codex@{short_hostname()}:01a27120", "reviewer"):
            with self.subTest(name=name):
                self.old_name(name, "codex", self.FIRST)
                sent = [self.send(name, "x")]
                ids = [sent[0]["id"]]
                self.execute("UPDATE messages SET to_agent = ? WHERE id = ?", name, ids[0])
                self.db.claim_messages(name, ids, ttl_seconds=3600)
                self.update()
                address = session_address("codex", self.FIRST)
                prompt = build_wake_prompt(name, sent, "codex")
                self.hook("codex", self.SECOND, event="UserPromptSubmit", prompt=prompt)  # copied by the user
                self.assertEqual(self.db.release_claims(name, ids)["released"], 1)  # it still waits
                self.db.claim_messages(name, ids, ttl_seconds=3600)
                self.hook("codex", self.FIRST, event="UserPromptSubmit", prompt=prompt)
                self.assertEqual(self.db.release_claims(name, ids)["released"], 0)  # none is left
                self.assertEqual(self.db.fetch_inbox(address, mark_read=False), [])

    def test_a_failed_acknowledgement_loses_no_message(self) -> None:
        self.hook("codex", self.FIRST)
        name = session_address("codex", self.FIRST)
        queued = self.db.send_message("someone@x", name, "queued")
        self.db.claim_messages(name, [queued["id"]], ttl_seconds=3600)
        self.db.send_message("someone@x", name, "another one")
        prompt = build_wake_prompt(name, [queued], "codex")
        with mock.patch("agent_bus.hook.AgentBusClient.ack_messages", side_effect=AgentBusError("offline")):
            received = self.hook("codex", self.FIRST, event="UserPromptSubmit", prompt=prompt)
        self.assertIn("another one", json.dumps(received))

    def test_a_wake_up_of_another_session_is_not_acknowledged(self) -> None:
        self.hook("codex", self.FIRST)
        name = session_address("codex", self.FIRST)
        sent = self.db.send_message("someone@x", name, "x")
        self.db.claim_messages(name, [sent["id"]], ttl_seconds=3600)
        prompt = build_wake_prompt(name, [sent], "codex")
        self.hook("codex", A, event="UserPromptSubmit", prompt=prompt)
        self.assertEqual(self.db.release_claims(name, [sent["id"]])["released"], 1)
        self.assertEqual(len(self.db.fetch_inbox(name)), 1)


class SubagentTest(IdentityTestCase):
    """A subagent works for its main conversation: it has no session of its own."""

    ROOT = {"conversationId": B, "rootConversationId": A}

    def antigravity(self, event: str, **payload: Any) -> dict[str, Any]:
        payload = {"hookEventName": event, "cwd": str(self.dir), **payload}
        return run_hook(payload, "antigravity", config_path=str(self.config), scope_key=PROCESS)

    def test_messages_wait_for_the_main_conversation(self) -> None:
        for client in ("claude", "codex"):
            with self.subTest(client=client):
                self.hook(client, A)
                self.db.send_message("someone@x", session_address(client, A), "hello")
                self.assertEqual(self.hook(client, A, agent_id="a1", agent_type="Explore"), {})
                self.assertIn("hello", json.dumps(self.hook(client, A)))

    def test_an_agent_chosen_at_start_is_not_a_subagent(self) -> None:
        self.hook("claude", A)
        self.db.send_message("someone@x", session_address("claude", A), "hello")
        self.assertIn("hello", json.dumps(self.hook("claude", A, agent_type="reviewer")))

    def test_a_subagent_of_antigravity_is_not_a_session(self) -> None:
        self.antigravity("PreInvocation", conversationId=A, rootConversationId=A)
        self.db.send_message("someone@x", session_address("antigravity", A), "hello")
        self.assertEqual(self.antigravity("PreInvocation", **self.ROOT), {})
        self.assertNotIn(session_address("antigravity", B), self.agents())
        self.assertEqual(
            self.address(self.server("antigravity"), {"antigravity.google/conversation_id": A}),
            session_address("antigravity", A),
        )
        self.assertIn("hello", json.dumps(self.antigravity("PreInvocation", conversationId=A, rootConversationId=A)))

    def test_a_subagent_is_a_contact_and_leaves_the_status(self) -> None:
        name = session_address("antigravity", A)
        self.antigravity("PreInvocation", conversationId=A, rootConversationId=A)
        for event, status in (("Stop", "busy"), ("PreInvocation", "busy")):
            with self.subTest(event=event):
                with self.db._connect() as conn:
                    conn.execute("UPDATE agents SET last_seen = last_seen - 1000")
                self.antigravity(event, **self.ROOT)
                self.assertEqual(self.agents()[name]["status"], status)
                self.assertGreater(self.agents()[name]["last_seen"], time.time() - 60)


class FilesTest(IdentityTestCase):
    def process_file(self, process: str = PROCESS) -> Path:
        return self.dir / f"agent_id_claude_{process}.sessions"

    def test_the_window_remembers_its_last_conversation(self) -> None:
        cfg = load_config(self.config)
        for session in (A, B, A):
            record_conversation("claude", cfg, session, PROCESS)
            self.assertEqual(window_conversation("claude", cfg, PROCESS), session)
        record_conversation("codex", cfg, A, PROCESS)  # it can show several at a time
        self.assertEqual([p.name for p in self.dir.glob("agent_id_*")], [self.process_file().name])

    def test_files_of_ended_processes_are_removed_after_a_day(self) -> None:
        started = Path("/proc/self/stat").read_text(encoding="utf-8").rpartition(")")[2].split()[19]
        alive = f"pid_{os.getpid()}_{started}"
        ended, recent, other = "pid_999999993_3", "pid_999999994_4", "0123456789"
        for process in (alive, ended, recent, other):
            for suffix in (".txt", ".sessions"):
                path = self.process_file(process).with_suffix(suffix)
                path.write_text("x\n", encoding="utf-8")
                if process != recent:
                    os.utime(path, (time.time() - 2 * 86400,) * 2)
        self.hook("claude", A)
        left = {p.name for p in self.dir.glob("agent_id_*")}
        for process in (alive, recent, other, PROCESS):
            self.assertIn(self.process_file(process).name, left)
        self.assertFalse([name for name in left if ended in name])

    def test_the_bus_works_when_nothing_can_be_saved(self) -> None:
        folder = self.dir / "read-only"
        folder.mkdir()
        self.config = self.config.replace(folder / "config.json")
        folder.chmod(0o500)
        self.addCleanup(folder.chmod, 0o700)
        self.hook("claude", A)
        self.assertEqual(self.address(self.server("claude"), conversation=A), session_address("claude", A))


class WatcherTest(IdentityTestCase):
    def test_it_asks_for_the_address(self) -> None:
        arguments = ["agent-bus-watch", "--client", "antigravity", "--config", str(self.config), "--timeout", "1"]
        with (
            mock.patch("sys.argv", arguments),
            mock.patch("sys.stderr") as stderr,
            self.assertRaises(SystemExit) as stopped,
        ):
            watch.main()
        self.assertEqual(stopped.exception.code, 2)
        self.assertIn("--agent-id", "".join(str(c.args[0]) for c in stderr.write.call_args_list))

    @unittest.skipUnless(Path("/proc/self/stat").is_file(), "requires /proc")
    def test_the_watcher_stops_when_its_client_is_gone(self) -> None:
        # The client is killed, and the shell between it and the watcher stays, as with Claude Code.
        watcher = Path(__file__).resolve().parent.parent / "bin" / "agent-bus-watch"
        name = session_address("antigravity", A)
        command = f"'{sys.executable}' '{watcher}' --agent-id '{name}' --interval 0.5 --config '{self.config}'; :"
        client = self.dir / "agy"
        client.write_text(f'#!/bin/sh\nsh -c "{command}" &\nwait\n', encoding="utf-8")
        client.chmod(0o755)
        environment = {k: v for k, v in os.environ.items() if k != "AGENT_BUS_SCOPE"}
        with subprocess.Popen(
            [str(client)], stdout=subprocess.PIPE, text=True, env=environment, start_new_session=True
        ) as process:
            try:
                deadline = time.monotonic() + 10
                while not self.db.list_agents() and time.monotonic() < deadline:
                    time.sleep(0.05)
                self.assertTrue(self.db.list_agents(), "the watcher did not start")
                process.kill()
                process.wait()
                self.db.send_message("claude@h:1", name, "Still there?")
                output, _ = process.communicate(timeout=10)  # ends with the watcher
            finally:
                with contextlib.suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)
        self.assertNotIn("Still there?", output)
        self.assertEqual(len(self.db.fetch_inbox(name, mark_read=False)), 1)


if __name__ == "__main__":
    unittest.main()
