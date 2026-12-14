"""Which session a hook or a tool call belongs to, and the name that it carries."""

from __future__ import annotations

import contextlib
import json
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from agent_bus.client import AgentBusError
from agent_bus.config import load_config, short_hostname
from agent_bus.db import AgentBusDB
from agent_bus.hook import run_hook
from agent_bus.identity import resolve_agent_id, session_agent_id
from agent_bus.mcp_server import MCPBusServer
from agent_bus.server import AgentBusHTTPServer
from agent_bus.wake_daemon import build_wake_prompt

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

    def server(self, client: str, process: str = PROCESS) -> MCPBusServer:
        return MCPBusServer(client, config_path=str(self.config), scope_key=process)

    def hook(
        self, client: str, session: str, event: str = "PostToolUse", process: str = PROCESS, **more: Any
    ) -> dict[str, Any]:
        payload = {"session_id": session, "hook_event_name": event, "cwd": str(self.dir), **more}
        return run_hook(payload, client, config_path=str(self.config), scope_key=process)

    def call(self, server: MCPBusServer, tool: str, meta: Any = None, **arguments: Any) -> str:
        params: dict[str, Any] = {"name": tool, "arguments": arguments}
        if meta is not None:
            params["_meta"] = meta
        reply = server.handle_request({"id": 1, "method": "tools/call", "params": params})
        assert reply is not None
        return "\n".join(part["text"] for part in reply["result"]["content"])

    def name_of(self, server: MCPBusServer, meta: Any = None) -> str:
        """The name that a tool call carries, as the agent reads it."""
        self.db.register_agent("someone@x", "claude", "x")
        return self.call(server, "bus_list_agents", meta).split("`")[1]

    def agents(self) -> dict[str, dict[str, Any]]:
        return {a["agent_id"]: a for a in self.db.list_agents()}


class CallerTest(IdentityTestCase):
    """The conversation that calls a tool, when several share one process."""

    def test_the_call_names_its_conversation(self) -> None:
        markers: list[tuple[str, dict[str, str]]] = [
            ("codex", {"sessionId": A, "threadId": "cccc3333-0000"}),
            ("codex", {"threadId": A}),
            (
                "antigravity",
                {
                    "antigravity.google/root_conversation_id": A,
                    "antigravity.google/conversation_id": "cccc3333-0000",
                },
            ),
            ("antigravity", {"antigravity.google/conversation_id": A}),
            ("opencode", {"ai.opencode/sessionID": A}),
        ]
        for client, meta in markers:
            with self.subTest(client=client, meta=meta):
                self.hook(client, A)
                self.hook(client, B)  # the last hook of the process
                self.assertEqual(self.name_of(self.server(client), meta), session_agent_id(client, A))

    def test_a_message_leaves_under_the_name_of_its_conversation(self) -> None:
        self.hook("codex", A)
        self.hook("codex", B)
        text = self.call(self.server("codex"), "bus_send_message", {"sessionId": A}, to="someone@x", body="hello")
        self.assertIn(f"from `{session_agent_id('codex', A)}`", text)

    def test_a_marker_of_another_client_or_of_another_type_is_ignored(self) -> None:
        self.hook("codex", A)
        for meta in ({"ai.opencode/sessionID": B}, {"sessionId": 12}, {"sessionId": " "}, {"sessionId": "x" * 500}, []):
            with self.subTest(meta=meta):
                self.assertEqual(self.name_of(self.server("codex"), meta), session_agent_id("codex", A))

    def test_one_conversation_needs_no_marker(self) -> None:
        self.hook("codex", A)
        self.assertEqual(self.name_of(self.server("codex")), session_agent_id("codex", A))

    def test_an_unknown_caller_is_not_taken_for_another(self) -> None:
        self.hook("codex", A)
        self.hook("codex", B)
        server = self.server("codex")
        text = self.call(server, "bus_send_message", to="someone@x", body="hello")
        self.assertIn(f"from `codex@{short_hostname()}`", text)
        self.assertIn("does not say which session", text)
        self.assertNotIn("does not say which session", self.call(server, "bus_list_agents", {"sessionId": A}))

    def test_an_unknown_caller_cannot_choose_a_name(self) -> None:
        self.hook("codex", A)
        self.hook("codex", B)
        text = self.call(self.server("codex"), "bus_register", name="reviewer")
        self.assertIn("does not say which session", text)
        self.assertNotIn("reviewer", self.agents())

    def test_a_wrong_call_is_not_judged_by_the_previous_one(self) -> None:
        self.hook("codex", A)
        self.hook("codex", B)
        server = self.server("codex")
        self.assertIn("does not say which session", self.call(server, "bus_list_agents"))
        params = {"name": "bus_list_agents", "arguments": ["bad"], "_meta": {"sessionId": A}}
        reply = server.handle_request({"id": 1, "method": "tools/call", "params": params})
        assert reply is not None
        self.assertNotIn("does not say which session", json.dumps(reply))

    def test_each_chat_of_copilot_in_vscode_has_its_server(self) -> None:
        with mock.patch.dict(os.environ, {"COPILOT_AGENT_SESSION_ID": A}):
            server = self.server("copilot-vscode")
            self.hook("copilot-vscode", A)
            self.hook("copilot-vscode", B)  # another chat of the same window works at the same time
            self.assertEqual(self.name_of(server), session_agent_id("copilot-vscode", A))
            self.call(server, "bus_register", name="reviewer")
            self.hook("copilot-vscode", B)
            self.assertEqual(self.name_of(server), "reviewer")
        self.assertIn(session_agent_id("copilot-vscode", B), self.agents())

    def test_copilot_in_vscode_without_identifier_follows_the_last_hook(self) -> None:
        self.hook("copilot-vscode", A)
        self.hook("copilot-vscode", B)
        self.hook("copilot-vscode", A)
        self.assertEqual(self.name_of(self.server("copilot-vscode")), session_agent_id("copilot-vscode", A))

    def test_a_tool_call_tells_the_bus_its_conversation(self) -> None:
        self.call(self.server("codex"), "bus_check_inbox", {"sessionId": A})
        self.assertEqual(self.agents()[session_agent_id("codex", A)]["metadata"]["session_id"], A)


class EnvironmentTest(IdentityTestCase):
    """Claude Code and Copilot CLI give the conversation in the environment of the server."""

    def test_before_the_first_hook(self) -> None:
        for client, variable in (("claude", "CLAUDE_CODE_SESSION_ID"), ("copilot-cli", "COPILOT_AGENT_SESSION_ID")):
            with self.subTest(client=client), mock.patch.dict(os.environ, {variable: A}):
                self.assertEqual(self.name_of(self.server(client)), session_agent_id(client, A))

    def test_a_client_started_from_claude_is_not_this_claude_session(self) -> None:
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": A}):
            for client in ("codex", "copilot-cli", "antigravity"):
                with self.subTest(client=client):
                    self.assertEqual(self.name_of(self.server(client)), f"{client}@{short_hostname()}")

    def test_a_conversation_changed_in_the_same_window(self) -> None:
        for client, variable in (("claude", "CLAUDE_CODE_SESSION_ID"), ("copilot-cli", "COPILOT_AGENT_SESSION_ID")):
            with self.subTest(client=client), mock.patch.dict(os.environ, {variable: A}):
                server = self.server(client)
                self.hook(client, A)
                self.hook(client, B)  # after /clear, the environment of the server stays
                self.assertEqual(self.name_of(server), session_agent_id(client, B))
                self.hook(client, A)
                self.assertEqual(self.name_of(server), session_agent_id(client, A))

    def test_without_a_known_process_the_environment_comes_first(self) -> None:
        cfg = load_config(self.config)
        for session in (A, B):  # two windows in the same folder
            resolve_agent_id("claude", cfg, cwd=str(self.dir), session_id=session, scope_key="")
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": A}):
            name = resolve_agent_id("claude", cfg, cwd=str(self.dir), scope_key="")
        self.assertEqual(name, session_agent_id("claude", A))


class AutomaticNameTest(IdentityTestCase):
    """Codex gives identifiers ordered by time: their first characters change every 65 seconds only."""

    FIRST = "01a27120-aec5-7b40-bcce-8c7a1f85304a"
    SECOND = "01a27120-f001-7abc-9def-0123456789ab"  # 17 seconds later

    def test_two_codex_conversations_of_the_same_minute(self) -> None:
        self.hook("codex", self.FIRST)
        self.hook("codex", self.SECOND)
        self.db.send_message("someone@x", session_agent_id("codex", self.FIRST), "for the first")
        self.assertNotIn("for the first", json.dumps(self.hook("codex", self.SECOND)))
        self.assertIn("for the first", json.dumps(self.hook("codex", self.FIRST)))

    def test_a_conversation_named_by_the_previous_version_keeps_what_it_has(self) -> None:
        old = f"codex@{short_hostname()}:01a27120"
        self.db.touch_agent(old, "codex", metadata_update={"session_id": self.FIRST}, repo="folder")
        self.db.join_topic(old, "shared", create=True)
        self.db.send_message("someone@x", old, "direct")
        self.db.send_message("someone@x", "#shared", "announcement")
        received = json.dumps(self.hook("codex", self.FIRST))
        self.assertIn("direct", received)
        self.assertIn("announcement", received)
        self.assertEqual(self.agents()[session_agent_id("codex", self.FIRST)]["topics"], ["shared"])
        self.db.send_message("someone@x", old, "sent to the old name")
        self.assertIn("sent to the old name", json.dumps(self.hook("codex", self.FIRST)))

    def test_a_wake_up_queued_under_another_name_of_the_session_is_acknowledged(self) -> None:
        old = f"codex@{short_hostname()}:01a27120"
        automatic = session_agent_id("codex", self.FIRST)
        for queued_for, chosen in (
            (old, ""),
            (old, "reviewer"),
            ("reviewer", "other"),
            (automatic, "other"),
        ):
            with self.subTest(queued_for=queued_for, chosen=chosen):
                self.db.touch_agent(queued_for, "codex", metadata_update={"session_id": self.FIRST}, repo="folder")
                self.db.join_topic(queued_for, "shared", create=True)
                sent = [self.db.send_message("someone@x", to, "x") for to in (queued_for, "#shared")]
                ids = [m["id"] for m in sent]
                self.db.claim_messages(queued_for, ids, ttl_seconds=3600)
                if chosen:
                    self.call(self.server("codex"), "bus_register", {"sessionId": self.FIRST}, name=chosen)
                prompt = build_wake_prompt(queued_for, sent, "codex")
                self.hook("codex", self.FIRST, event="UserPromptSubmit", prompt=prompt)
                self.assertEqual(self.db.release_claims(queued_for, ids)["released"], 0)  # none is left
                self.assertEqual(self.db.fetch_inbox(chosen or automatic, mark_read=False), [])

    def test_a_wake_up_copied_into_a_conversation_with_the_same_old_name(self) -> None:
        old = f"codex@{short_hostname()}:01a27120"
        self.db.touch_agent(old, "codex", metadata_update={"session_id": self.FIRST})
        sent = self.db.send_message("someone@x", old, "for the first")
        self.db.claim_messages(old, [sent["id"]], ttl_seconds=3600)
        prompt = build_wake_prompt(old, [sent], "codex")
        self.hook("codex", self.SECOND, event="UserPromptSubmit", prompt=prompt)
        self.assertEqual(self.db.release_claims(old, [sent["id"]])["released"], 1)
        self.assertIn("for the first", json.dumps(self.hook("codex", self.FIRST)))

    def test_a_failed_acknowledgement_loses_no_message(self) -> None:
        self.hook("codex", self.FIRST)
        name = session_agent_id("codex", self.FIRST)
        queued = self.db.send_message("someone@x", name, "queued")
        self.db.claim_messages(name, [queued["id"]], ttl_seconds=3600)
        self.db.send_message("someone@x", name, "another one")
        prompt = build_wake_prompt(name, [queued], "codex")
        with mock.patch("agent_bus.hook.AgentBusClient.ack_messages", side_effect=AgentBusError("offline")):
            received = self.hook("codex", self.FIRST, event="UserPromptSubmit", prompt=prompt)
        self.assertIn("another one", json.dumps(received))

    def test_a_wake_up_of_another_session_is_not_acknowledged(self) -> None:
        self.hook("codex", self.FIRST)
        name = session_agent_id("codex", self.FIRST)
        sent = self.db.send_message("someone@x", name, "x")
        self.db.claim_messages(name, [sent["id"]], ttl_seconds=3600)
        prompt = build_wake_prompt(name, [sent], "codex")
        self.hook("codex", A, event="UserPromptSubmit", prompt=prompt)
        self.assertEqual(self.db.release_claims(name, [sent["id"]])["released"], 1)
        self.assertEqual(len(self.db.fetch_inbox(name)), 1)


class ChosenNameTest(IdentityTestCase):
    def test_a_name_belongs_to_one_conversation(self) -> None:
        self.hook("codex", A)
        self.call(self.server("codex"), "bus_register", {"sessionId": A}, name="reviewer")
        self.db.send_message("someone@x", "reviewer", "only for A")
        self.assertNotIn("only for A", json.dumps(self.hook("codex", B)))
        self.assertIn("only for A", json.dumps(self.hook("codex", A)))
        self.assertIn(session_agent_id("codex", B), self.agents())

    def test_a_name_that_looks_automatic_is_kept(self) -> None:
        name = f"claude@{short_hostname()}:api"
        self.hook("claude", A)
        server = self.server("claude")
        self.call(server, "bus_register", name=name)
        self.hook("claude", A)
        self.assertEqual(self.name_of(server), name)

    def test_a_name_survives_a_restart(self) -> None:
        self.hook("claude", A)
        self.call(self.server("claude"), "bus_register", name="reviewer")
        self.hook("claude", A, process="pid_999999992_2")
        self.assertEqual(self.name_of(self.server("claude", "pid_999999992_2")), "reviewer")

    def test_clear_gives_another_name_and_resume_gives_it_back(self) -> None:
        self.hook("claude", A)
        server = self.server("claude")
        self.call(server, "bus_register", name="reviewer")
        self.hook("claude", B)
        self.assertEqual(self.name_of(server), session_agent_id("claude", B))
        self.hook("claude", A)
        self.assertEqual(self.name_of(server), "reviewer")

    def test_a_name_chosen_before_the_first_hook(self) -> None:
        server = self.server("codex")
        self.call(server, "bus_register", name="reviewer")
        self.assertEqual(self.name_of(server), "reviewer")
        self.hook("codex", A)
        self.hook("codex", B)
        self.assertEqual(self.name_of(server, {"sessionId": A}), "reviewer")
        self.assertEqual(self.name_of(server, {"sessionId": B}), session_agent_id("codex", B))

    def test_the_name_of_the_configuration_wins(self) -> None:
        self.hook("codex", A)
        self.call(self.server("codex"), "bus_register", {"sessionId": A}, name="reviewer")
        with mock.patch.dict(os.environ, {"AGENT_BUS_AGENT_ID": "fixed"}):
            self.assertEqual(self.name_of(self.server("codex"), {"sessionId": A}), "fixed")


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
                self.db.send_message("someone@x", session_agent_id(client, A), "hello")
                self.assertEqual(self.hook(client, A, agent_id="a1", agent_type="Explore"), {})
                self.assertIn("hello", json.dumps(self.hook(client, A)))

    def test_an_agent_chosen_at_start_is_not_a_subagent(self) -> None:
        self.hook("claude", A)
        self.db.send_message("someone@x", session_agent_id("claude", A), "hello")
        self.assertIn("hello", json.dumps(self.hook("claude", A, agent_type="reviewer")))

    def test_a_subagent_of_antigravity_is_not_a_session(self) -> None:
        self.antigravity("PreInvocation", conversationId=A, rootConversationId=A)
        self.db.send_message("someone@x", session_agent_id("antigravity", A), "hello")
        self.assertEqual(self.antigravity("PreInvocation", **self.ROOT), {})
        self.assertNotIn(session_agent_id("antigravity", B), self.agents())
        self.assertEqual(self.name_of(self.server("antigravity")), session_agent_id("antigravity", A))
        self.assertIn("hello", json.dumps(self.antigravity("PreInvocation", conversationId=A, rootConversationId=A)))

    def test_a_subagent_is_a_contact_and_leaves_the_status(self) -> None:
        name = session_agent_id("antigravity", A)
        self.antigravity("PreInvocation", conversationId=A, rootConversationId=A)
        for event, status in (("Stop", "busy"), ("PreInvocation", "busy")):
            with self.subTest(event=event):
                with self.db._connect() as conn:
                    conn.execute("UPDATE agents SET last_seen = last_seen - 1000")
                self.antigravity(event, **self.ROOT)
                self.assertEqual(self.agents()[name]["status"], status)
                self.assertGreater(self.agents()[name]["last_seen"], time.time() - 60)


class FilesTest(IdentityTestCase):
    def process_file(self, client: str = "codex", process: str = PROCESS) -> Path:
        return self.dir / f"agent_id_{client}_{process}.txt"

    def test_a_server_of_the_previous_version_still_reads_its_name(self) -> None:
        self.hook("codex", A)
        self.assertEqual(self.process_file().read_text(encoding="utf-8").strip(), session_agent_id("codex", A))

    def test_an_automatic_name_left_by_the_previous_version_is_not_adopted(self) -> None:
        self.process_file().write_text(session_agent_id("codex", A) + "\n", encoding="utf-8")
        self.hook("codex", B)
        self.assertIn(session_agent_id("codex", B), self.agents())

    def test_files_of_ended_processes_are_removed_after_a_day(self) -> None:
        alive = (
            f"pid_{os.getpid()}_{Path('/proc/self/stat').read_text(encoding='utf-8').rpartition(')')[2].split()[19]}"
        )
        ended, recent, other = "pid_999999993_3", "pid_999999994_4", "0123456789"
        for process in (alive, ended, recent, other):
            for suffix in (".txt", ".sessions"):
                path = self.process_file(process=process).with_suffix(suffix)
                path.write_text("x\n", encoding="utf-8")
                if process != recent:
                    os.utime(path, (time.time() - 2 * 86400,) * 2)
        self.hook("codex", A)
        left = {p.name for p in self.dir.glob("agent_id_*")}
        for process in (alive, recent, other, PROCESS):
            self.assertIn(self.process_file(process=process).name, left)
        self.assertFalse([name for name in left if ended in name])

    def test_an_empty_list_of_conversations(self) -> None:
        self.process_file("claude").with_suffix(".sessions").touch()
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_SESSION_ID": A}):
            self.assertEqual(self.name_of(self.server("claude")), session_agent_id("claude", A))

    def test_the_list_of_conversations_stays_short(self) -> None:
        for _ in range(300):
            for session in (A, B):
                resolve_agent_id("claude", load_config(self.config), session_id=session, scope_key=PROCESS)
        path = self.process_file("claude").with_suffix(".sessions")
        self.assertLess(path.stat().st_size, 20_000)
        self.assertEqual(self.name_of(self.server("claude")), session_agent_id("claude", B))

    def test_the_bus_works_when_nothing_can_be_saved(self) -> None:
        folder = self.dir / "read-only"
        folder.mkdir()
        self.config = self.config.replace(folder / "config.json")
        folder.chmod(0o500)
        self.addCleanup(folder.chmod, 0o700)
        self.hook("codex", A)
        self.assertEqual(self.name_of(self.server("codex"), {"sessionId": A}), session_agent_id("codex", A))


class WatcherTest(IdentityTestCase):
    def test_the_watcher_of_an_unknown_session_does_not_start(self) -> None:
        from agent_bus import watch

        self.hook("antigravity", A)
        self.hook("antigravity", B)
        arguments = ["agent-bus-watch", "--client", "antigravity", "--config", str(self.config), "--timeout", "1"]
        with (
            mock.patch("sys.argv", arguments),
            mock.patch("agent_bus.identity.detect_ancestor_scope", return_value=PROCESS),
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
        name = session_agent_id("antigravity", A)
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
