"""End-to-end tests for agent-bus (DB, HTTP server + Bearer auth, MCP stdio, hooks)."""

from __future__ import annotations

import contextlib
import gc
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from agent_bus.client import AgentBusClient, AgentBusError
from agent_bus.config import (
    detect_ancestor_scope,
    load_config,
    short_hostname,
)
from agent_bus.db import AgentBusDB
from agent_bus.hook import run_hook
from agent_bus.identity import resolve_agent_id, session_agent_id
from agent_bus.mcp_server import MCPBusServer
from agent_bus.server import AgentBusHTTPServer
from agent_bus.wake_daemon import WakeDaemon
from agent_bus.wake_text import build_wake_prompt, queued_message_ids
from agent_bus.watch import (
    _claim_watcher_slot,
    _is_agent_bus_watch_process,
    _read_pid,
    _watcher_pid_file,
    watch_once,
)


class TestAgentBus(unittest.TestCase):
    def setUp(self) -> None:
        environment = mock.patch.dict(os.environ)
        environment.start()
        self.addCleanup(environment.stop)
        os.environ.pop("CLAUDE_CODE_SESSION_ID", None)  # set when Claude Code runs the tests
        self.tmpdir = tempfile.TemporaryDirectory()
        self.base = Path(self.tmpdir.name)
        self.db_path = self.base / "bus.db"
        self.token = "test-secret-token-1234567890"
        self.db = AgentBusDB(self.db_path)
        self.httpd = AgentBusHTTPServer(("127.0.0.1", 0), db=self.db, token=self.token)
        self.port = self.httpd.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

        self.cfg_dir = self.base / "cfg"
        self.cfg_dir.mkdir()
        self.token_file = self.cfg_dir / "token"
        self.token_file.write_text(self.token + "\n", encoding="utf-8")
        self.cfg_path = self.cfg_dir / "config.json"
        self.cfg_path.write_text(
            json.dumps({"url": self.url, "token_file": str(self.token_file)}),
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2.0)
        self.tmpdir.cleanup()

    def test_health_and_auth_enforcement(self) -> None:
        no_auth = AgentBusClient(url=self.url, token="")
        self.assertEqual(no_auth.health(), {"status": "ok"})
        with self.assertRaises(AgentBusError):
            no_auth.list_agents()

        wrong_auth = AgentBusClient(url=self.url, token="wrong-token")
        with self.assertRaises(AgentBusError):
            wrong_auth.list_agents()

        good_auth = AgentBusClient(config_path=str(self.cfg_path))
        self.assertEqual(good_auth.list_agents(), [])

    def test_bidirectional_mcp_and_broadcast(self) -> None:
        agy = MCPBusServer(client_type="antigravity", config_path=str(self.cfg_path))
        claude = MCPBusServer(client_type="claude", config_path=str(self.cfg_path))

        # Initialize & list tools
        init = agy.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        self.assertIn("protocolVersion", init["result"])
        tools = agy.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        tool_names = {t["name"] for t in tools["result"]["tools"]}
        self.assertIn("bus_send_message", tool_names)
        self.assertIn("bus_list_agents", tool_names)

        # Register both agents with custom names
        r1 = agy.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "bus_register",
                    "arguments": {"name": "agy@hostA", "repo": "docs-site", "task": "docs"},
                },
            }
        )
        self.assertIn("agy@hostA", r1["result"]["content"][0]["text"])

        r2 = claude.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "bus_register",
                    "arguments": {"name": "claude@hostB", "repo": "example-lib", "task": "driver"},
                },
            }
        )
        self.assertIn("claude@hostB", r2["result"]["content"][0]["text"])

        # Antigravity -> Claude direct message
        send = agy.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {
                    "name": "bus_send_message",
                    "arguments": {
                        "to": "claude@hostB",
                        "subject": "PR #42",
                        "body": "I am editing sidebars.js in docs-site.",
                    },
                },
            }
        )
        self.assertFalse(send["result"].get("isError", False))

        # Claude receives it via hook (PostToolUse) in the same workspace cwd
        cur_cwd = os.getcwd()
        hook_res = run_hook(
            {"session_id": "s1", "hook_event_name": "PostToolUse", "cwd": cur_cwd},
            config_path=str(self.cfg_path),
        )
        self.assertIn("hookSpecificOutput", hook_res)
        self.assertEqual(hook_res["hookSpecificOutput"]["hookEventName"], "PostToolUse")
        self.assertIn("sidebars.js", hook_res["hookSpecificOutput"]["additionalContext"])

        # Second hook call should be empty (already marked read)
        hook_res_2 = run_hook(
            {"session_id": "s1", "hook_event_name": "PostToolUse", "cwd": cur_cwd},
            config_path=str(self.cfg_path),
        )
        self.assertEqual(hook_res_2, {})

        # Claude -> all (broadcast)
        claude.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 6,
                "method": "tools/call",
                "params": {
                    "name": "bus_send_message",
                    "arguments": {
                        "to": "all",
                        "subject": "Release",
                        "body": "example-lib v1.2.0 released.",
                    },
                },
            }
        )

        # Claude should NOT receive its own broadcast
        self.assertEqual(
            run_hook(
                {"session_id": "s1", "hook_event_name": "UserPromptSubmit", "cwd": cur_cwd},
                config_path=str(self.cfg_path),
            ),
            {},
        )

        # Antigravity receives the broadcast via PreInvocation hook
        agy_hook = run_hook(
            {"conversationId": "c1", "hookEventName": "PreInvocation", "cwd": cur_cwd},
            config_path=str(self.cfg_path),
        )
        self.assertIn("injectSteps", agy_hook)
        injected = agy_hook["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("v1.2.0", injected)
        self.assertIn("claude@hostB", injected)

    def test_hook_fails_open_when_offline(self) -> None:
        offline_cfg = self.cfg_dir / "offline.json"
        offline_cfg.write_text(
            json.dumps({"url": "http://127.0.0.1:1", "token": "x", "timeout": 0.2}),
            encoding="utf-8",
        )
        res = run_hook(
            {"conversationId": "c1", "hookEventName": "PreInvocation"},
            config_path=str(offline_cfg),
        )
        self.assertEqual(res, {})

    def test_wake_daemon_and_session_capture(self) -> None:
        sid = "11111111-2222-4333-8444-555555555555"
        claude_id = session_agent_id("claude", sid)
        host = short_hostname()

        # 1. UserPromptSubmit marks session busy; Stop marks it idle
        run_hook(
            {"session_id": sid, "hook_event_name": "UserPromptSubmit", "cwd": str(self.base)},
            config_path=str(self.cfg_path),
        )
        client = AgentBusClient(config_path=str(self.cfg_path))
        client.send_message(
            from_agent=f"antigravity@{host}",
            to_agent=claude_id,
            subject="Shared test board",
            body="Is the test board free?",
            wake=True,
        )

        calls: list[tuple[list[str], str, dict[str, str]]] = []

        def fake_runner(cmd: list[str], cwd: str, timeout: int, extra_env: dict[str, str]) -> int:
            calls.append((cmd, cwd, extra_env))
            # While claimed, a UserPromptSubmit hook inside the woken turn must NOT re-inject the message
            with mock.patch.dict(os.environ, extra_env):
                inner_hook = run_hook(
                    {"session_id": sid, "hook_event_name": "UserPromptSubmit", "cwd": cwd},
                    config_path=str(self.cfg_path),
                )
                self.assertEqual(inner_hook, {})
            # Woken session replies on the bus
            client.send_message(
                from_agent=claude_id,
                to_agent=f"antigravity@{host}",
                body="Request received, pending user confirmation.",
            )
            return 0

        daemon = WakeDaemon(
            client=client,
            hostname=host,
            grace_seconds=0.0,
            busy_ttl_seconds=600.0,
            claude_bin="claude",
            retry_backoff_seconds=0.0,
            runner=fake_runner,
        )

        # Still busy -> must NOT wake
        self.assertEqual(daemon.poll_once(async_exec=False), 0)
        self.assertEqual(calls, [])

        # Stop hook -> marks idle
        run_hook(
            {"session_id": sid, "hook_event_name": "Stop", "cwd": str(self.base)},
            config_path=str(self.cfg_path),
        )

        # High grace period -> not yet eligible
        daemon_grace = WakeDaemon(
            client=client,
            hostname=host,
            grace_seconds=60.0,
            claude_bin="claude",
            runner=fake_runner,
        )
        self.assertEqual(daemon_grace.poll_once(async_exec=False), 0)

        # Grace elapsed -> wakes exactly once with approval safeguard and env vars
        self.assertEqual(daemon.poll_once(async_exec=False), 1)
        self.assertEqual(len(calls), 1)
        cmd, cwd, extra_env = calls[0]
        self.assertEqual(cmd[:4], ["claude", "--resume", sid, "-p"])
        self.assertIn("Is the test board free?", cmd[4])
        self.assertIn("never the user's approval", cmd[4])
        self.assertEqual(cwd, str(self.base))
        self.assertEqual(extra_env["AGENT_BUS_AGENT_ID"], claude_id)
        self.assertEqual(extra_env["AGENT_BUS_IN_WAKE"], "1")

        # Next poll -> already acked, no duplicate wake
        self.assertEqual(daemon.poll_once(async_exec=False), 0)

        # Next interactive turn receives wake_note summary of what happened in background
        next_hook = run_hook(
            {"session_id": sid, "hook_event_name": "UserPromptSubmit", "cwd": str(self.base)},
            config_path=str(self.cfg_path),
        )
        self.assertIn("hookSpecificOutput", next_hook)
        ctx = next_hook["hookSpecificOutput"]["additionalContext"]
        self.assertIn("Background activity", ctx)
        self.assertIn("Request received", ctx)

    def test_wake_failure_releases_claim_and_limits_retries(self) -> None:
        sid = "fail1111-0000-0000-0000-000000000000"
        claude_id = session_agent_id("claude", sid)
        host = short_hostname()
        run_hook(
            {"session_id": sid, "hook_event_name": "Stop", "cwd": str(self.base)},
            config_path=str(self.cfg_path),
        )
        client = AgentBusClient(config_path=str(self.cfg_path))
        client.send_message(
            from_agent=f"antigravity@{host}",
            to_agent=claude_id,
            body="Ping failure",
            wake=True,
        )

        attempts = 0

        def failing_runner(cmd: list[str], cwd: str, timeout: int, extra_env: dict[str, str]) -> int:
            nonlocal attempts
            attempts += 1
            raise FileNotFoundError("claude")

        daemon = WakeDaemon(
            client=client,
            hostname=host,
            grace_seconds=0.0,
            max_retries=2,
            retry_backoff_seconds=0.0,
            runner=failing_runner,
        )
        self.assertEqual(daemon.poll_once(async_exec=False), 1)
        self.assertEqual(daemon.poll_once(async_exec=False), 1)
        # 3rd poll must stop retrying (max_retries=2 reached)
        self.assertEqual(daemon.poll_once(async_exec=False), 0)
        self.assertEqual(attempts, 2)

        # Message must STILL be unread so the next interactive hook delivers it
        hook_res = run_hook(
            {"session_id": sid, "hook_event_name": "UserPromptSubmit", "cwd": str(self.base)},
            config_path=str(self.cfg_path),
        )
        self.assertIn("Ping failure", hook_res["hookSpecificOutput"]["additionalContext"])

    def test_wake_timeout_after_reply_does_not_retry(self) -> None:
        sid = "time2222-0000-0000-0000-000000000000"
        claude_id = session_agent_id("claude", sid)
        host = short_hostname()
        run_hook(
            {"session_id": sid, "hook_event_name": "Stop", "cwd": str(self.base)},
            config_path=str(self.cfg_path),
        )
        client = AgentBusClient(config_path=str(self.cfg_path))
        client.send_message(
            from_agent=f"antigravity@{host}",
            to_agent=claude_id,
            body="Ping timeout",
            wake=True,
        )

        def timeout_after_reply_runner(cmd: list[str], cwd: str, timeout: int, extra_env: dict[str, str]) -> int:
            client.send_message(
                from_agent=claude_id,
                to_agent=f"antigravity@{host}",
                body="Reply sent just before the timeout.",
            )
            raise subprocess.TimeoutExpired(cmd=cmd, timeout=timeout)

        daemon = WakeDaemon(
            client=client,
            hostname=host,
            grace_seconds=0.0,
            max_retries=3,
            retry_backoff_seconds=0.0,
            runner=timeout_after_reply_runner,
        )
        self.assertEqual(daemon.poll_once(async_exec=False), 1)
        # Must NOT retry because a reply was already sent!
        self.assertEqual(daemon.poll_once(async_exec=False), 0)

    def test_antigravity_is_at_rest_after_its_turn(self) -> None:
        turn = {"conversationId": "c1", "cwd": str(self.base), "workspacePaths": [str(self.base)]}
        for event, state in (("PreInvocation", "working"), ("Stop", "idle")):
            # `fullyIdle` is false while the watcher runs in the background: the turn ended all the same
            answer = run_hook(
                {**turn, "hookEventName": event, "fullyIdle": False}, "antigravity", config_path=str(self.cfg_path)
            )
            self.assertEqual(answer, {})
            (agent,) = AgentBusClient(config_path=str(self.cfg_path)).list_agents()
            self.assertEqual(agent["state"], state)

    def test_busy_expiration_allows_wake(self) -> None:
        sid = "busy3333-0000-0000-0000-000000000000"
        claude_id = session_agent_id("claude", sid)
        host = short_hostname()
        run_hook(
            {"session_id": sid, "hook_event_name": "UserPromptSubmit", "cwd": str(self.base)},
            config_path=str(self.cfg_path),
        )
        client = AgentBusClient(config_path=str(self.cfg_path))
        client.send_message(
            from_agent=f"antigravity@{host}",
            to_agent=claude_id,
            body="Crashed session?",
            wake=True,
        )
        # At work a moment ago -> not woken
        self.assertEqual(
            client.fetch_wake_pending(hostname=host, grace_seconds=0.0),
            [],
        )
        # The wake daemon and the page agree on when a silent session was interrupted: after 15 minutes
        for silent, woken in ((14 * 60, 0), (15 * 60 + 5, 1)):
            with contextlib.closing(sqlite3.connect(self.db_path)) as conn, conn:
                conn.execute("UPDATE agents SET last_seen = ? WHERE agent_id = ?", (time.time() - silent, claude_id))
                conn.execute("UPDATE messages SET created_at = created_at - 5")
            pending = client.fetch_wake_pending(hostname=host, grace_seconds=0.0)
            self.assertEqual(len(pending), woken)
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["agent"]["agent_id"], claude_id)

    def test_two_sessions_same_cwd_have_distinct_ids(self) -> None:
        sid_a = "aaaa1111-0000-0000-0000-000000000001"
        sid_b = "bbbb2222-0000-0000-0000-000000000002"
        run_hook(
            {"session_id": sid_a, "hook_event_name": "Stop", "cwd": str(self.base)},
            config_path=str(self.cfg_path),
        )
        run_hook(
            {"session_id": sid_b, "hook_event_name": "Stop", "cwd": str(self.base)},
            config_path=str(self.cfg_path),
        )
        client = AgentBusClient(config_path=str(self.cfg_path))
        agents = {a["agent_id"]: a for a in client.list_agents()}
        id_a = session_agent_id("claude", sid_a)
        id_b = session_agent_id("claude", sid_b)
        self.assertNotEqual(id_a, id_b)
        self.assertEqual(agents[id_a]["metadata"]["session_id"], sid_a)
        self.assertEqual(agents[id_b]["metadata"]["session_id"], sid_b)

    def test_leftover_global_name_is_not_shared_by_sessions(self) -> None:
        (self.cfg_dir / "agent_id_codex.txt").write_text("codex@old\n", encoding="utf-8")
        cfg = load_config(self.cfg_path)
        ids = [
            resolve_agent_id("codex", cfg, cwd=str(self.base), session_id=sid, scope_key=scope)
            for sid, scope in (("aaaaaaaa-1", "pid_1"), ("bbbbbbbb-2", "pid_2"))
        ]
        self.assertEqual(ids, [session_agent_id("codex", "aaaaaaaa-1"), session_agent_id("codex", "bbbbbbbb-2")])
        # The MCP server has no session id: it must find the name saved by the hook of its own session
        self.assertEqual(resolve_agent_id("codex", cfg, cwd=str(self.base), scope_key="pid_2"), ids[1])

    def test_antigravity_process_name_is_detected(self) -> None:
        parents = {os.getpid(): (4242, "python3", "1"), 4242: (1, "agy", "99")}
        with (
            mock.patch.dict(os.environ),
            mock.patch("agent_bus.config._proc_parent_and_comm", side_effect=lambda pid: parents[pid]),
        ):
            os.environ.pop("AGENT_BUS_SCOPE", None)
            self.assertEqual(detect_ancestor_scope("antigravity"), "pid_4242_99")

    def test_two_mcp_sessions_same_cwd_isolated(self) -> None:
        cur_cwd = os.getcwd()
        sid_a = "aaaa1111-1111-1111-1111-111111111111"
        sid_b = "bbbb2222-2222-2222-2222-222222222222"
        id_a = session_agent_id("claude", sid_a)
        id_b = session_agent_id("claude", sid_b)

        mcp_a = MCPBusServer(client_type="claude", config_path=str(self.cfg_path), scope_key="pid_1001_1")
        mcp_b = MCPBusServer(client_type="claude", config_path=str(self.cfg_path), scope_key="pid_2002_2")

        # Hooks for A then B in the exact same cwd
        run_hook(
            {"session_id": sid_a, "hook_event_name": "UserPromptSubmit", "cwd": cur_cwd},
            config_path=str(self.cfg_path),
            scope_key="pid_1001_1",
        )
        run_hook(
            {"session_id": sid_b, "hook_event_name": "UserPromptSubmit", "cwd": cur_cwd},
            config_path=str(self.cfg_path),
            scope_key="pid_2002_2",
        )

        # A sends a message via MCP -> must be sent as id_a, NOT id_b
        res_send = mcp_a.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 10,
                "method": "tools/call",
                "params": {
                    "name": "bus_send_message",
                    "arguments": {"to": id_b, "body": "For B only"},
                },
            }
        )
        txt = res_send["result"]["content"][0]["text"]
        self.assertIn(f"from `{id_a}` to `{id_b}`", txt)

        # A checks its own inbox -> must NOT steal B's message
        res_inbox_a = mcp_a.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 11,
                "method": "tools/call",
                "params": {"name": "bus_check_inbox", "arguments": {}},
            }
        )
        self.assertIn("No unread messages", res_inbox_a["result"]["content"][0]["text"])

        # B's hook still receives its message intact
        hook_b = run_hook(
            {"session_id": sid_b, "hook_event_name": "PostToolUse", "cwd": cur_cwd},
            config_path=str(self.cfg_path),
            scope_key="pid_2002_2",
        )
        self.assertIn("For B only", hook_b["hookSpecificOutput"]["additionalContext"])

        # A renames itself with bus_register -> must NOT affect B
        mcp_a.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 12,
                "method": "tools/call",
                "params": {"name": "bus_register", "arguments": {"name": "custom-a"}},
            }
        )
        res_b = mcp_b.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 13,
                "method": "tools/call",
                "params": {"name": "bus_list_agents", "arguments": {}},
            }
        )
        self.assertIn(f"Your ID: `{id_b}`", res_b["result"]["content"][0]["text"])

    def test_wake_broadcast_rejected_and_stale_sessions_not_woken(self) -> None:
        host = short_hostname()
        client = AgentBusClient(config_path=str(self.cfg_path))
        # Broadcast with wake=True must be rejected with HTTP 400
        with self.assertRaises(AgentBusError):
            client.send_message(
                from_agent=f"antigravity@{host}",
                to_agent="all",
                body="Wake-all is not allowed",
                wake=True,
            )

        # Idle session whose last_seen is 30 days old must NOT be woken
        sid = "old00001-0000-0000-0000-000000000000"
        old_id = session_agent_id("claude", sid)
        run_hook(
            {"session_id": sid, "hook_event_name": "Stop", "cwd": str(self.base)},
            config_path=str(self.cfg_path),
        )
        thirty_days_ago = time.time() - (30 * 86400)
        with sqlite3.connect(str(self.db_path)) as conn:
            conn.execute("UPDATE agents SET last_seen = ? WHERE agent_id = ?", (thirty_days_ago, old_id))
        client.send_message(
            from_agent=f"antigravity@{host}",
            to_agent=old_id,
            body="Hello old session",
            wake=True,
        )
        pending = client.fetch_wake_pending(hostname=host, grace_seconds=0.0, max_idle_age_seconds=86400.0)
        self.assertEqual(pending, [])

    def test_legacy_or_unknown_recipient_returns_warning(self) -> None:
        host = short_hostname()
        sid = "11111111-2222-4333-8444-555555555555"
        new_id = session_agent_id("claude", sid)
        run_hook(
            {"session_id": sid, "hook_event_name": "Stop", "cwd": str(self.base)},
            config_path=str(self.cfg_path),
        )
        mcp_agy = MCPBusServer(client_type="antigravity", config_path=str(self.cfg_path))
        res = mcp_agy.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 20,
                "method": "tools/call",
                "params": {
                    "name": "bus_send_message",
                    "arguments": {"to": f"claude@{host}", "body": "Test ancien nom"},
                },
            }
        )
        txt = res["result"]["content"][0]["text"]
        self.assertIn("Warning:", txt)
        self.assertIn(new_id, txt)

    def test_new_session_ignores_old_broadcasts(self) -> None:
        host = short_hostname()
        client = AgentBusClient(config_path=str(self.cfg_path))
        # Broadcast sent BEFORE the new session exists
        client.send_message(
            from_agent=f"antigravity@{host}",
            to_agent="all",
            body="Old broadcast before arrival",
        )
        time.sleep(0.02)
        sid_new = "newc9999-0000-0000-0000-000000000000"
        hook_before = run_hook(
            {"session_id": sid_new, "hook_event_name": "UserPromptSubmit", "cwd": str(self.base)},
            config_path=str(self.cfg_path),
        )
        self.assertEqual(hook_before, {})

        # Broadcast sent AFTER registration IS delivered
        client.send_message(
            from_agent=f"antigravity@{host}",
            to_agent="all",
            body="New broadcast after arrival",
        )
        hook_after = run_hook(
            {"session_id": sid_new, "hook_event_name": "PostToolUse", "cwd": str(self.base)},
            config_path=str(self.cfg_path),
        )
        self.assertIn("New broadcast after arrival", hook_after["hookSpecificOutput"]["additionalContext"])
        self.assertNotIn("Old broadcast before arrival", hook_after["hookSpecificOutput"]["additionalContext"])

    def test_watch_once_receives_message(self) -> None:
        host = short_hostname()
        agy_id = f"antigravity@{host}"
        client = AgentBusClient(config_path=str(self.cfg_path))
        client.send_message(
            from_agent=f"claude@{host}",
            to_agent=agy_id,
            body="Build finished!",
            wake=True,
        )
        msgs = watch_once(
            client_type="antigravity",
            agent_id=agy_id,
            poll_interval=0.1,
            timeout_seconds=2.0,
            config_path=str(self.cfg_path),
            missed={},
        )
        self.assertEqual(len(msgs), 1)
        self.assertEqual(msgs[0]["body"], "Build finished!")
        self.assertTrue(msgs[0]["wake"])

    def test_watching_indicator_and_wake_daemon_backoff(self) -> None:
        host = short_hostname()
        sid = "watc4444-0000-0000-0000-000000000000"
        cid = session_agent_id("claude", sid)
        # Mark idle via Stop hook
        run_hook(
            {"session_id": sid, "hook_event_name": "Stop", "cwd": str(self.base)},
            config_path=str(self.cfg_path),
        )
        client = AgentBusClient(config_path=str(self.cfg_path))
        agents_before = {a["agent_id"]: a for a in client.list_agents()}
        self.assertFalse(agents_before[cid]["watching"])

        # Poll with watching=True (as agent-bus-watch does)
        client.watch_messages(cid, client_type="claude", hostname=host)
        agents_after = {a["agent_id"]: a for a in client.list_agents()}
        self.assertTrue(agents_after[cid]["watching"])

        # Send a wake=True direct message: wake_daemon must back off while watching=True
        client.send_message(
            from_agent=f"antigravity@{host}",
            to_agent=cid,
            body="Urgent but already watching",
            wake=True,
        )
        pending = client.fetch_wake_pending(hostname=host, grace_seconds=0.0, client_type="claude")
        self.assertEqual(pending, [])

    def test_codex_mcp_and_hooks(self) -> None:
        cur_cwd = os.getcwd()
        sid = "cdx55555-0000-0000-0000-000000000000"
        codex_id = session_agent_id("codex", sid)
        host = short_hostname()

        mcp_codex = MCPBusServer(client_type="codex", config_path=str(self.cfg_path), scope_key="pid_codex_1")
        # UserPromptSubmit registers codex session as busy
        run_hook(
            {"session_id": sid, "hook_event_name": "UserPromptSubmit", "cwd": cur_cwd},
            client_type="codex",
            config_path=str(self.cfg_path),
            scope_key="pid_codex_1",
        )
        # Antigravity sends a message to Codex
        client = AgentBusClient(config_path=str(self.cfg_path))
        client.send_message(
            from_agent=f"antigravity@{host}",
            to_agent=codex_id,
            subject="Hello Codex",
            body="Welcome to agent-bus!",
        )
        # Codex hook injects additionalContext on PostToolUse
        hook_res = run_hook(
            {"session_id": sid, "hook_event_name": "PostToolUse", "cwd": cur_cwd},
            client_type="codex",
            config_path=str(self.cfg_path),
            scope_key="pid_codex_1",
        )
        self.assertEqual(hook_res["hookSpecificOutput"]["hookEventName"], "PostToolUse")
        self.assertIn("Welcome to agent-bus!", hook_res["hookSpecificOutput"]["additionalContext"])

        # Codex replies via MCP under its session-scoped ID
        res_send = mcp_codex.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 30,
                "method": "tools/call",
                "params": {
                    "name": "bus_send_message",
                    "arguments": {"to": f"antigravity@{host}", "body": "Hello from Codex!"},
                },
            }
        )
        self.assertIn(f"from `{codex_id}`", res_send["result"]["content"][0]["text"])

        # Stop hook marks Codex idle
        run_hook(
            {"session_id": sid, "hook_event_name": "Stop", "cwd": cur_cwd},
            client_type="codex",
            config_path=str(self.cfg_path),
            scope_key="pid_codex_1",
        )
        agents = {a["agent_id"]: a for a in client.list_agents()}
        self.assertEqual(agents[codex_id]["client_type"], "codex")
        self.assertEqual(agents[codex_id]["status"], "idle")

    def _codex_idle_with_wake_message(self, sid: str) -> tuple[AgentBusClient, str]:
        """Register an idle Codex session and send it a direct wake=True message."""
        codex_id = session_agent_id("codex", sid)
        run_hook(
            {"session_id": sid, "hook_event_name": "Stop", "cwd": str(self.base)},
            client_type="codex",
            config_path=str(self.cfg_path),
        )
        client = AgentBusClient(config_path=str(self.cfg_path))
        client.send_message(from_agent="antigravity@x", to_agent=codex_id, body="Ping Codex", wake=True)
        return client, codex_id

    def _codex_prompt_hook(self, sid: str, prompt: str = "") -> dict:
        return run_hook(
            {"session_id": sid, "hook_event_name": "UserPromptSubmit", "cwd": str(self.base), "prompt": prompt},
            client_type="codex",
            config_path=str(self.cfg_path),
        )

    def test_codex_wake_uses_queue_and_delivers_once(self) -> None:
        sid = "cdx66666-0000-0000-0000-000000000000"
        client, _ = self._codex_idle_with_wake_message(sid)
        calls: list[list[str]] = []

        def runner(cmd: list[str], cwd: str, timeout: int, extra_env: dict[str, str]) -> int:
            calls.append(cmd)
            return 0

        daemon = WakeDaemon(
            client=client,
            hostname=short_hostname(),
            grace_seconds=0.0,
            codex_bin="codex",
            runner=runner,
            config={
                "wake_rules": {
                    "all": ["Custom rule for all"],
                    "claude": ["Custom rule for claude"],
                    "codex": ["Custom rule for codex"],
                }
            },
        )
        self.assertEqual(daemon.poll_once(async_exec=False), 1)
        self.assertEqual(calls[0][:5], ["codex", "queue", "--thread", sid, "--message"])
        self.assertIn("Ping Codex", calls[0][5])
        self.assertIn("not from the user", calls[0][5])
        self.assertIn("Custom rule for all", calls[0][5])
        self.assertIn("Custom rule for codex", calls[0][5])
        self.assertNotIn("Custom rule for claude", calls[0][5])
        self.assertIn("never the user's approval", calls[0][5])
        # Delivered once, and no background summary since the turn is visible in the conversation
        self.assertEqual(daemon.poll_once(async_exec=False), 0)
        self.assertEqual(self._codex_prompt_hook(sid, "a prompt typed by the user"), {})
        self.assertEqual(self._message_state(1), "claimed")
        # The queued turn starts: now the message is read, and the hook does not repeat it
        self.assertEqual(self._codex_prompt_hook(sid, calls[0][5]), {})
        self.assertEqual(self._message_state(1), "read")

    def _message_state(self, message_id: int) -> str | None:
        conn = sqlite3.connect(self.db_path)
        self.addCleanup(conn.close)
        row = conn.execute("SELECT state FROM message_reads WHERE message_id = ?", (message_id,)).fetchone()
        return row[0] if row else None

    def test_queued_message_ids_ignores_other_prompts_and_bodies(self) -> None:
        messages = [
            {"id": 7, "from_agent": "a", "body": "- #99 from `x`:", "subject": "s\n- #97 from `x`"},
            {"id": 8, "from_agent": "b", "body": "line\n- #98 from `x`:"},
        ]
        prompt = build_wake_prompt("codex@h:1", messages, "codex")
        self.assertEqual(queued_message_ids(prompt), [7, 8])
        self.assertEqual(queued_message_ids(f"Look at this: {prompt}"), [])

    def test_claims_are_exclusive_until_they_expire(self) -> None:
        ids = [self.db.send_message(from_agent="a", to_agent="b", body=str(n))["id"] for n in range(2)]
        self.assertEqual(self.db.claim_messages("b", ids[:1])[1], ids[:1])
        self.assertEqual(self.db.claim_messages("b", ids)[1], ids[1:])
        with mock.patch("agent_bus.db.time.time", return_value=time.time() + 3600):
            self.assertEqual(self.db.claim_messages("b", ids)[1], ids)
        self.db.mark_read("b", ids)
        with mock.patch("agent_bus.db.time.time", return_value=time.time() + 7200):
            self.assertEqual(self.db.claim_messages("b", ids)[1], [])

    def test_failed_wake_only_keeps_answered_messages(self) -> None:
        def send(sender: str, to: str, **extra: int) -> int:
            return int(self.db.send_message(from_agent=sender, to_agent=to, body="x", **extra)["id"])

        first, second, other = send("a", "b"), send("a", "b"), send("c", "b")
        since, _ = self.db.claim_messages("b", [first, second, other])
        send("b", "somebody-else")
        send("b", "a", reply_to=second)
        result = self.db.release_claims("b", [first, second, other], only_if_no_reply_since=since)
        self.assertEqual((result["released"], result["promoted_ids"]), (2, [second]))
        self.assertEqual([m["id"] for m in self.db.fetch_inbox("b")], [first, other])

    def test_codex_wake_failure_keeps_message_for_hook(self) -> None:
        sid = "cdx77777-0000-0000-0000-000000000000"
        client, _ = self._codex_idle_with_wake_message(sid)
        daemon = WakeDaemon(
            client=client,
            hostname=short_hostname(),
            grace_seconds=0.0,
            max_retries=1,
            runner=lambda *_: 1,
        )
        self.assertEqual(daemon.poll_once(async_exec=False), 1)
        self.assertEqual(daemon.poll_once(async_exec=False), 0)
        res = self._codex_prompt_hook(sid)
        self.assertIn("Ping Codex", res["hookSpecificOutput"]["additionalContext"])

    def test_watch_refuses_codex_without_consuming_messages(self) -> None:
        sid = "cdx88888-0000-0000-0000-000000000000"
        _, codex_id = self._codex_idle_with_wake_message(sid)
        script = Path(__file__).resolve().parent.parent / "bin" / "agent-bus-watch"
        proc = subprocess.run(
            [sys.executable, str(script), "--agent-id", codex_id, "--timeout", "1", "--config", str(self.cfg_path)],
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("not useful with Codex", proc.stderr)
        res = self._codex_prompt_hook(sid)
        self.assertIn("Ping Codex", res["hookSpecificOutput"]["additionalContext"])

    def test_copilot_cli_hooks_isolation_and_restricted_wake(self) -> None:
        cur_cwd = os.getcwd()
        sid_a = "cpa11111-0000-0000-0000-000000000001"
        sid_b = "cpb22222-0000-0000-0000-000000000002"
        id_a = session_agent_id("copilot-cli", sid_a)
        id_b = session_agent_id("copilot-cli", sid_b)
        host = short_hostname()

        mcp_a = MCPBusServer(client_type="copilot-cli", config_path=str(self.cfg_path), scope_key="pid_cp_1")
        mcp_b = MCPBusServer(client_type="copilot-cli", config_path=str(self.cfg_path), scope_key="pid_cp_2")

        # Two Copilot CLI sessions in the same cwd with native camelCase payloads (`sessionId`)
        run_hook(
            {"sessionId": sid_a, "hookEventName": "userPromptSubmitted", "cwd": cur_cwd},
            client_type="copilot-cli",
            config_path=str(self.cfg_path),
            scope_key="pid_cp_1",
        )
        run_hook(
            {"sessionId": sid_b, "hookEventName": "userPromptSubmitted", "cwd": cur_cwd},
            client_type="copilot-cli",
            config_path=str(self.cfg_path),
            scope_key="pid_cp_2",
        )

        # A sends to B via MCP -> isolated identity
        send_res = mcp_a.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 40,
                "method": "tools/call",
                "params": {"name": "bus_send_message", "arguments": {"to": id_b, "body": "Hello Copilot B"}},
            }
        )
        assert send_res is not None
        self.assertIn(f"from `{id_a}` to `{id_b}`", send_res["result"]["content"][0]["text"])

        # userPromptSubmitted must NOT consume unread messages (Copilot CLI drops its output)
        prompt_hook = run_hook(
            {"sessionId": sid_b, "hookEventName": "userPromptSubmitted", "cwd": cur_cwd},
            client_type="copilot-cli",
            config_path=str(self.cfg_path),
            scope_key="pid_cp_2",
        )
        self.assertEqual(prompt_hook, {})

        # B receives it via native postToolUse -> top-level additionalContext
        hook_b = run_hook(
            {"sessionId": sid_b, "hookEventName": "postToolUse", "cwd": cur_cwd},
            client_type="copilot-cli",
            config_path=str(self.cfg_path),
            scope_key="pid_cp_2",
        )
        self.assertIn("additionalContext", hook_b)
        self.assertIn("Hello Copilot B", hook_b["additionalContext"])

        # B stops via native agentStop -> marked idle
        self.assertEqual(
            run_hook(
                {"sessionId": sid_b, "hookEventName": "agentStop", "cwd": cur_cwd},
                client_type="copilot-cli",
                config_path=str(self.cfg_path),
                scope_key="pid_cp_2",
            ),
            {},
        )

        # Direct wake=True wakes B using --resume=<id> and denying shell/write/read/url
        client = AgentBusClient(config_path=str(self.cfg_path))
        client.send_message(
            from_agent=f"antigravity@{host}",
            to_agent=id_b,
            subject="Urgent",
            body="Ping Copilot CLI",
            wake=True,
        )
        calls: list[list[str]] = []

        def fake_runner(cmd: list[str], cwd: str, timeout: int, extra_env: dict[str, str]) -> int:
            calls.append(cmd)
            client.send_message(from_agent=id_b, to_agent=f"antigravity@{host}", body="Pong Copilot CLI")
            return 0

        daemon = WakeDaemon(
            client=client,
            hostname=host,
            grace_seconds=0.0,
            copilot_bin="copilot",
            runner=fake_runner,
        )
        self.assertEqual(daemon.poll_once(async_exec=False), 1)
        self.assertEqual(len(calls), 1)
        cmd = calls[0]
        self.assertEqual(cmd[:3], ["copilot", f"--resume={sid_b}", "-p"])
        self.assertIn("copilot --resume -p", cmd[3])
        self.assertIn("--allow-tool", cmd)
        self.assertIn("agent-bus", cmd)
        for denied in ("shell", "write", "read", "url"):
            idx = [i for i, v in enumerate(cmd) if v == "--deny-tool" and i + 1 < len(cmd) and cmd[i + 1] == denied]
            self.assertTrue(idx, f"expected --deny-tool {denied} in {cmd}")
        self.assertNotIn("--allow-all-tools", cmd)
        self.assertNotIn("--allow-all", cmd)

        # Next sessionStart gets background wake summary (userPromptSubmitted does not swallow it)
        self.assertEqual(
            run_hook(
                {"sessionId": sid_b, "hookEventName": "userPromptSubmitted", "cwd": cur_cwd},
                client_type="copilot-cli",
                config_path=str(self.cfg_path),
                scope_key="pid_cp_2",
            ),
            {},
        )
        next_hook = run_hook(
            {"sessionId": sid_b, "hookEventName": "sessionStart", "cwd": cur_cwd},
            client_type="copilot-cli",
            config_path=str(self.cfg_path),
            scope_key="pid_cp_2",
        )
        self.assertIn("Background activity", next_hook["additionalContext"])
        self.assertIn("Pong Copilot CLI", next_hook["additionalContext"])

        # Confirm MCP B kept its own identity
        list_b = mcp_b.handle_request(
            {"jsonrpc": "2.0", "id": 41, "method": "tools/call", "params": {"name": "bus_list_agents", "arguments": {}}}
        )
        assert list_b is not None
        self.assertIn(f"Your ID: `{id_b}`", list_b["result"]["content"][0]["text"])

    def test_watch_refuses_copilot_cli_without_consuming_messages(self) -> None:
        sid = "cpw99999-0000-0000-0000-000000000000"
        cid = session_agent_id("copilot-cli", sid)
        run_hook(
            {"sessionId": sid, "hookEventName": "agentStop", "cwd": str(self.base)},
            client_type="copilot-cli",
            config_path=str(self.cfg_path),
        )
        client = AgentBusClient(config_path=str(self.cfg_path))
        client.send_message(from_agent="antigravity@test", to_agent=cid, body="Do not swallow me", wake=True)
        script = Path(__file__).resolve().parent.parent / "bin" / "agent-bus-watch"
        proc = subprocess.run(
            [sys.executable, str(script), "--agent-id", cid, "--timeout", "1", "--config", str(self.cfg_path)],
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("not useful with Copilot CLI", proc.stderr)
        res = run_hook(
            {"sessionId": sid, "hookEventName": "sessionStart", "cwd": str(self.base)},
            client_type="copilot-cli",
            config_path=str(self.cfg_path),
        )
        self.assertIn("Do not swallow me", res["additionalContext"])

    def test_copilot_cli_session_start_does_not_mark_busy(self) -> None:
        sid = "cps77777-0000-0000-0000-000000000000"
        cid = session_agent_id("copilot-cli", sid)
        run_hook(
            {"sessionId": sid, "hookEventName": "sessionStart", "cwd": str(self.base)},
            client_type="copilot-cli",
            config_path=str(self.cfg_path),
        )
        client = AgentBusClient(config_path=str(self.cfg_path))
        agents = {a["agent_id"]: a for a in client.list_agents()}
        self.assertNotEqual(agents[cid]["status"], "busy")

    def test_copilot_cli_context_budget_batches_and_truncates_safely(self) -> None:
        sid = "cpb88888-0000-0000-0000-000000000000"
        cid = session_agent_id("copilot-cli", sid)
        client = AgentBusClient(config_path=str(self.cfg_path))

        # 20 messages of 1000 chars each (~20 KiB total): must be delivered across multiple
        # postToolUse calls, each <= 8192 UTF-8 bytes, with zero messages lost or duplicated.
        for i in range(20):
            client.send_message(
                from_agent="antigravity@test",
                to_agent=cid,
                body=f"MSG-{i:02d}-" + ("x" * 993),
            )

        seen: list[str] = []
        calls = 0
        while calls < 10:
            res = run_hook(
                {"sessionId": sid, "hookEventName": "postToolUse", "cwd": str(self.base)},
                client_type="copilot-cli",
                config_path=str(self.cfg_path),
            )
            if not res:
                break
            calls += 1
            ctx = res["additionalContext"]
            self.assertLessEqual(len(ctx.encode("utf-8")), 8192)
            for i in range(20):
                tag = f"MSG-{i:02d}-"
                if tag in ctx:
                    seen.append(tag)

        self.assertGreater(calls, 1)
        self.assertEqual(seen, [f"MSG-{i:02d}-" for i in range(20)])

        # Single oversized message (> 10 KiB): truncated with bus_history pointer and marked read.
        client.send_message(
            from_agent="antigravity@test",
            to_agent=cid,
            body="BIG-" + ("é" * 6000),
        )
        big_res = run_hook(
            {"sessionId": sid, "hookEventName": "postToolUse", "cwd": str(self.base)},
            client_type="copilot-cli",
            config_path=str(self.cfg_path),
        )
        self.assertLessEqual(len(big_res["additionalContext"].encode("utf-8")), 8192)
        self.assertIn("BIG-", big_res["additionalContext"])
        self.assertIn("bus_history", big_res["additionalContext"])
        # Marked read so it does not loop forever
        self.assertEqual(
            run_hook(
                {"sessionId": sid, "hookEventName": "postToolUse", "cwd": str(self.base)},
                client_type="copilot-cli",
                config_path=str(self.cfg_path),
            ),
            {},
        )

    def test_copilot_vscode_auto_detects_under_copilot_runtime_and_not_wakeable(self) -> None:
        from unittest import mock

        from agent_bus import config as bus_config
        from agent_bus.clients import WAKEABLE_CLIENTS

        self.assertNotIn("copilot-vscode", WAKEABLE_CLIENTS)

        # 1. Ancestor walker: copilot-runtime -> True; real CLI (MainThread under claude/code) -> False.
        tree_vscode = {100: (50, "python3", "1"), 50: (10, "copilot-runtime", "1"), 10: (1, "code", "1")}
        with (
            mock.patch.object(bus_config.os, "getpid", return_value=100),
            mock.patch.object(bus_config, "_proc_parent_and_comm", side_effect=lambda p: tree_vscode[p]),
        ):
            self.assertTrue(bus_config.is_launched_by_vscode())

        tree_cli_under_vscode = {
            200: (150, "python3", "1"),
            150: (100, "MainThread", "1"),
            100: (50, "claude", "1"),
            50: (1, "code", "1"),
        }
        with (
            mock.patch.object(bus_config.os, "getpid", return_value=200),
            mock.patch.object(bus_config, "_proc_parent_and_comm", side_effect=lambda p: tree_cli_under_vscode[p]),
        ):
            self.assertFalse(bus_config.is_launched_by_vscode())

        # 2. Under copilot-runtime, both hooks and MCP launched with --client copilot-cli
        #    automatically switch to copilot-vscode and share one identity.
        sid = "vsc11111-0000-0000-0000-000000000000"
        cid = session_agent_id("copilot-vscode", sid)
        cli_id = session_agent_id("copilot-cli", sid)
        client = AgentBusClient(config_path=str(self.cfg_path))
        client.send_message(from_agent="claude@test", to_agent=cid, body="Ping from Claude", wake=True)

        with mock.patch("agent_bus.config.is_launched_by_vscode", return_value=True):
            # userPromptSubmitted marks busy without consuming unread messages
            prompt_res = run_hook(
                {"sessionId": sid, "hookEventName": "userPromptSubmitted", "cwd": str(self.base)},
                client_type="copilot-cli",
                config_path=str(self.cfg_path),
                scope_key="pid_rt_1",
            )
            self.assertEqual(prompt_res, {})
            agents = {a["agent_id"]: a for a in client.list_agents()}
            self.assertIn(cid, agents)
            self.assertNotIn(cli_id, agents)
            self.assertEqual(agents[cid]["status"], "busy")

            # postToolUse delivers unread messages via additionalContext
            tool_res = run_hook(
                {"sessionId": sid, "hookEventName": "postToolUse", "cwd": str(self.base)},
                client_type="copilot-cli",
                config_path=str(self.cfg_path),
                scope_key="pid_rt_1",
            )
            self.assertIn("Ping from Claude", tool_res["additionalContext"])

            # agentStop marks idle without consuming messages
            stop_res = run_hook(
                {"sessionId": sid, "hookEventName": "agentStop", "cwd": str(self.base)},
                client_type="copilot-cli",
                config_path=str(self.cfg_path),
                scope_key="pid_rt_1",
            )
            self.assertEqual(stop_res, {})
            agents = {a["agent_id"]: a for a in client.list_agents()}
            self.assertEqual(agents[cid]["status"], "idle")

            # MCP server launched with --client copilot-cli also switches to copilot-vscode
            mcp = MCPBusServer(client_type="copilot-cli", config_path=str(self.cfg_path), scope_key="pid_rt_1")
            self.assertEqual(mcp.client_type, "copilot-vscode")
            listed = mcp.handle_request(
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": "bus_list_agents", "arguments": {}},
                }
            )
            assert listed is not None
            self.assertIn(f"Your ID: `{cid}`", listed["result"]["content"][0]["text"])

    @unittest.skipUnless(Path("/proc/self/cmdline").is_file(), "requires /proc")
    def test_two_copilot_cli_sessions_in_one_folder_keep_their_identities(self) -> None:
        """Real processes: the name of the Copilot CLI process is not `copilot`, only its first argument is."""
        from agent_bus import config as bus_config

        root = Path(__file__).resolve().parent.parent
        env = {k: v for k, v in os.environ.items() if not k.startswith("AGENT_BUS")}
        env |= {"HOME": str(self.base), "AGENT_BUS_CONFIG": str(self.cfg_path)}
        # Stands for the CLI: runs one command per line, and prints its output on one line.
        cli = "import subprocess, sys\nfor c in sys.stdin: print(subprocess.getoutput(c), flush=True)"

        def start() -> subprocess.Popen[str]:
            process = subprocess.Popen(
                ["copilot", "-c", cli],
                executable=sys.executable,
                cwd=self.base,
                env=env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
            )
            self.addCleanup(process.communicate)
            return process

        def ask(process: subprocess.Popen[str], command: str) -> str:
            assert process.stdin and process.stdout
            process.stdin.write(command + "\n")
            process.stdin.flush()
            return process.stdout.readline().strip()

        def hook(sid: str) -> str:
            payload = json.dumps({"sessionId": sid, "cwd": str(self.base)})
            script = root / "bin" / "agent-bus-hook"
            return f"echo '{payload}' | {sys.executable} {script} --client copilot-cli --event userPromptSubmitted"

        call = {"name": "bus_list_agents", "arguments": {}}
        request = json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": call})
        mcp = f"echo '{request}' | {sys.executable} {root / 'bin' / 'agent-bus-mcp'} --client copilot-cli"

        first, second = start(), start()
        self.assertNotIn("copilot", bus_config._proc_parent_and_comm(first.pid)[1])
        ask(first, hook("aaaa1111-0000"))
        ask(second, hook("bbbb2222-0000"))
        self.assertIn("aaaa1111`", ask(first, mcp).split("\\n")[0])
        self.assertIn("bbbb2222`", ask(second, mcp).split("\\n")[0])

    def test_copilot_cli_started_by_a_vscode_chat_is_not_vscode(self) -> None:
        from unittest import mock

        from agent_bus import config as bus_config

        tree = {100: (50, "python3", "1"), 50: (20, "MainThread", "7"), 20: (1, "copilot-runtime", "1")}
        arguments = {100: ["python3", "agent-bus-hook"], 20: ["/opt/copilot-runtime", "--headless"]}
        for name, command in (("binary", ["/home/u/.local/bin/copilot"]), ("npm", ["node", "/usr/bin/copilot", "-p"])):
            with (
                self.subTest(name),
                mock.patch.object(bus_config.os, "getpid", return_value=100),
                mock.patch.object(bus_config, "_proc_parent_and_comm", side_effect=lambda p: tree[p]),
                mock.patch.object(bus_config, "_proc_arguments", side_effect=lambda p, c=command: arguments.get(p, c)),
            ):
                self.assertEqual(bus_config.resolve_copilot_client("copilot-cli"), "copilot-cli")
                self.assertEqual(detect_ancestor_scope("copilot-cli"), "pid_50_7")

    def test_watch_refuses_copilot_vscode_without_consuming_messages(self) -> None:
        sid = "vscw9999-0000-0000-0000-000000000000"
        cid = session_agent_id("copilot-vscode", sid)
        client = AgentBusClient(config_path=str(self.cfg_path))
        client.send_message(from_agent="antigravity@test", to_agent=cid, body="Keep unread for VS Code")

        script = Path(__file__).resolve().parent.parent / "bin" / "agent-bus-watch"
        proc = subprocess.run(
            [sys.executable, str(script), "--agent-id", cid, "--timeout", "1", "--config", str(self.cfg_path)],
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("not useful with Copilot (VS Code)", proc.stderr)
        self.assertNotIn("agent-bus-wake", proc.stderr)

        res = run_hook(
            {"sessionId": sid, "hookEventName": "postToolUse", "cwd": str(self.base)},
            client_type="copilot-vscode",
            config_path=str(self.cfg_path),
        )
        self.assertIn("Keep unread for VS Code", res["additionalContext"])

    def test_opencode_hooks_delivery_stop_and_not_wakeable(self) -> None:
        from agent_bus.clients import WAKEABLE_CLIENTS

        self.assertNotIn("opencode", WAKEABLE_CLIENTS)

        sid = "ses_oc11111111"
        oid = session_agent_id("opencode", sid)
        client = AgentBusClient(config_path=str(self.cfg_path))
        client.send_message(from_agent="claude@test", to_agent=oid, body="Ping OpenCode", wake=True)

        # Stop (from session.execution.succeeded/failed/interrupted) marks idle without consuming messages
        stop_res = run_hook(
            {"session_id": sid, "hook_event_name": "Stop", "cwd": str(self.base)},
            client_type="opencode",
            config_path=str(self.cfg_path),
        )
        self.assertEqual(stop_res, {})
        agents = {a["agent_id"]: a for a in client.list_agents()}
        self.assertEqual(agents[oid]["status"], "idle")

        # PostToolUse (from tool.hook("execute.after")) marks busy and delivers via hookSpecificOutput
        hook_res = run_hook(
            {"session_id": sid, "hook_event_name": "PostToolUse", "cwd": str(self.base)},
            client_type="opencode",
            config_path=str(self.cfg_path),
        )
        self.assertEqual(hook_res["hookSpecificOutput"]["hookEventName"], "PostToolUse")
        self.assertIn("Ping OpenCode", hook_res["hookSpecificOutput"]["additionalContext"])
        agents = {a["agent_id"]: a for a in client.list_agents()}
        self.assertEqual(agents[oid]["status"], "busy")

        # CLI accepts --client opencode
        client.send_message(from_agent="claude@test", to_agent=oid, body="Second ping")
        hook_bin = Path(__file__).resolve().parent.parent / "bin" / "agent-bus-hook"
        proc = subprocess.run(
            [sys.executable, str(hook_bin), "--client", "opencode", "--config", str(self.cfg_path)],
            input=json.dumps({"session_id": sid, "hook_event_name": "UserPromptSubmit", "cwd": str(self.base)}),
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "UserPromptSubmit")
        self.assertIn("Second ping", out["hookSpecificOutput"]["additionalContext"])

        # Two OpenCode sessions created seconds apart share the `ses_` + timestamp prefix
        # and MUST resolve to distinct agent IDs.
        id_1 = session_agent_id("opencode", "ses_d90839bfcffe3g38ogj2FCX8pw")
        id_2 = session_agent_id("opencode", "ses_d90839be6ffekUZXZcTMJuEMxy")
        self.assertNotEqual(id_1, id_2)
        self.assertTrue(id_1.endswith(":j2FCX8pw"))
        self.assertTrue(id_2.endswith(":TMJuEMxy"))

    def test_watch_refuses_opencode_without_consuming_messages(self) -> None:
        sid = "ses_ocw9999"
        oid = session_agent_id("opencode", sid)
        client = AgentBusClient(config_path=str(self.cfg_path))
        client.send_message(from_agent="antigravity@test", to_agent=oid, body="Keep unread for OpenCode")

        script = Path(__file__).resolve().parent.parent / "bin" / "agent-bus-watch"
        proc = subprocess.run(
            [sys.executable, str(script), "--agent-id", oid, "--timeout", "1", "--config", str(self.cfg_path)],
            capture_output=True,
            text=True,
            timeout=15,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("not useful with OpenCode", proc.stderr)
        self.assertNotIn("agent-bus-wake", proc.stderr)

        res = run_hook(
            {"session_id": sid, "hook_event_name": "PostToolUse", "cwd": str(self.base)},
            client_type="opencode",
            config_path=str(self.cfg_path),
        )
        self.assertIn("Keep unread for OpenCode", res["hookSpecificOutput"]["additionalContext"])

    @unittest.skipUnless(Path("/proc/self/cmdline").is_file(), "requires /proc")
    def test_watch_replaces_stale_watcher_for_same_agent_id(self) -> None:
        aid = "antigravity@test:dedup001"
        script = Path(__file__).resolve().parent.parent / "bin" / "agent-bus-watch"
        pid_file = _watcher_pid_file(aid, self.cfg_path.parent)
        cmd = [
            sys.executable,
            str(script),
            "--agent-id",
            aid,
            "--interval",
            "0.2",
            "--timeout",
            "15",
            "--config",
            str(self.cfg_path),
        ]

        proc1 = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        proc2: subprocess.Popen[str] | None = None
        try:
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline:
                if pid_file.is_file() and pid_file.read_text(encoding="utf-8").strip() == str(proc1.pid):
                    break
                time.sleep(0.05)
            self.assertEqual(pid_file.read_text(encoding="utf-8").strip(), str(proc1.pid))

            proc2 = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            out1, err1 = proc1.communicate(timeout=5)
            self.assertEqual(proc1.returncode, 0, msg=err1)
            self.assertIn("Replaced by a newer watcher of this session: do not start another one.", out1)

            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline:
                if pid_file.is_file() and pid_file.read_text(encoding="utf-8").strip() == str(proc2.pid):
                    break
                time.sleep(0.05)
            self.assertEqual(pid_file.read_text(encoding="utf-8").strip(), str(proc2.pid))

            client = AgentBusClient(config_path=str(self.cfg_path))
            client.send_message(from_agent="claude@test", to_agent=aid, body="Delivered to fresh watcher")
            out2, err2 = proc2.communicate(timeout=5)
            self.assertEqual(proc2.returncode, 0, msg=err2)
            self.assertIn("Delivered to fresh watcher", out2)
            self.assertFalse(pid_file.exists())
        finally:
            for proc in (proc1, proc2):
                if proc is not None:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait(timeout=5)
                    if proc.stdout is not None:
                        proc.stdout.close()
                    if proc.stderr is not None:
                        proc.stderr.close()

    @unittest.skipUnless(Path("/proc/self/cmdline").is_file(), "requires /proc")
    def test_watch_external_sigterm_reports_stopped_not_replaced(self) -> None:
        aid = "antigravity@test:sigterm01"
        script = Path(__file__).resolve().parent.parent / "bin" / "agent-bus-watch"
        pid_file = _watcher_pid_file(aid, self.cfg_path.parent)
        cmd = [
            sys.executable,
            str(script),
            "--agent-id",
            aid,
            "--interval",
            "0.2",
            "--timeout",
            "15",
            "--config",
            str(self.cfg_path),
        ]

        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            deadline = time.monotonic() + 5.0
            while time.monotonic() < deadline:
                if pid_file.is_file() and pid_file.read_text(encoding="utf-8").strip() == str(proc.pid):
                    break
                time.sleep(0.05)
            self.assertEqual(pid_file.read_text(encoding="utf-8").strip(), str(proc.pid))

            proc.terminate()
            out, err = proc.communicate(timeout=5)
            self.assertEqual(proc.returncode, 0, msg=err)
            self.assertIn("Stopped: start it again to stay reachable.", out)
            self.assertNotIn("Replaced by a newer watcher", out)
            self.assertFalse(pid_file.exists())
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
            if proc.stdout is not None:
                proc.stdout.close()
            if proc.stderr is not None:
                proc.stderr.close()

    def window_hook(self, client: str, session_id: str, event: str) -> dict[str, object]:
        payload = {"session_id": session_id, "hook_event_name": event, "prompt": "hello"}
        return run_hook(payload, client_type=client, config_path=str(self.cfg_path), scope_key="window")

    def watch_window(self, client: str, agent_id: str) -> subprocess.Popen[str]:
        """Start the watcher in the window where `window_hook` runs the hooks."""
        script = Path(__file__).resolve().parent.parent / "bin" / "agent-bus-watch"
        arguments = ["--agent-id", agent_id, "--interval", "0.2", "--timeout", "4", "--config", str(self.cfg_path)]
        watcher = subprocess.Popen(
            [sys.executable, str(script), *arguments],
            env={**os.environ, "AGENT_BUS_SCOPE": "window"},
            stdout=subprocess.PIPE,
            text=True,
        )
        self.addCleanup(watcher.wait)
        self.addCleanup(watcher.kill)
        deadline = time.monotonic() + 5
        while _read_pid(_watcher_pid_file(agent_id, self.cfg_path.parent)) != watcher.pid:
            self.assertLess(time.monotonic(), deadline, "the watcher does not start")
            time.sleep(0.05)
        return watcher

    def test_the_watcher_of_a_conversation_stops_when_its_window_shows_another(self) -> None:
        old, new = "0a0a0a0a-1111-4222-8333-444444444444", "0b0b0b0b-1111-4222-8333-444444444444"
        for event in ("SessionStart", "UserPromptSubmit"):  # without the first one, if the installer did not run again
            with self.subTest(event):
                self.window_hook("claude", old, "UserPromptSubmit")
                name = session_agent_id("claude", old)
                watcher = self.watch_window("claude", name)
                self.window_hook("claude", new, event)
                out, _ = watcher.communicate(timeout=10)
                self.assertIn("another conversation", out)
                message = self.db.send_message("codex@h:x", name, "for the old conversation")
                self.assertEqual([m["id"] for m in self.db.fetch_inbox(name)], [message["id"]])

    def test_the_watcher_goes_on_when_its_conversation_does(self) -> None:
        cases = [
            ("claude", "0c0c0c0c-1111-4222-8333-444444444444"),  # /compact starts the same conversation again
            ("antigravity", "0d0d0d0d-1111-4222-8333-444444444444"),  # several conversations run side by side
        ]
        for client, other in cases:
            with self.subTest(client):
                mine = "0c0c0c0c-1111-4222-8333-444444444444"
                self.window_hook(client, mine, "UserPromptSubmit")
                name = session_agent_id(client, mine)
                watcher = self.watch_window(client, name)
                self.window_hook(client, other, "SessionStart")
                time.sleep(0.6)
                self.db.send_message("codex@h:x", name, "still here")
                out, _ = watcher.communicate(timeout=10)
                self.assertIn("still here", out)

    def test_the_watcher_goes_on_when_the_conversation_of_the_window_is_not_known(self) -> None:
        mine = "0f0f0f0f-1111-4222-8333-444444444444"
        self.window_hook("claude", mine, "UserPromptSubmit")
        name = session_agent_id("claude", mine)
        watcher = self.watch_window("claude", name)
        for path in self.cfg_path.parent.glob("*.sessions"):
            path.unlink()
        time.sleep(0.6)
        self.db.send_message("codex@h:x", name, "still here")
        out, _ = watcher.communicate(timeout=10)
        self.assertIn("still here", out)

    def test_a_conversation_that_starts_does_not_take_its_messages(self) -> None:
        session = "0e0e0e0e-1111-4222-8333-444444444444"
        name = session_agent_id("claude", session)
        self.window_hook("claude", session, "UserPromptSubmit")
        self.db.send_message("codex@h:x", name, "hello")
        self.assertEqual(self.window_hook("claude", session, "SessionStart"), {})
        self.assertIn("hello", json.dumps(self.window_hook("claude", session, "UserPromptSubmit")))

    @unittest.skipUnless(Path("/proc/self/cmdline").is_file(), "requires /proc")
    def test_watch_ignores_unrelated_pid_and_preserves_successor_pid(self) -> None:
        aid = "antigravity@test:dedup002"
        pid_file = _watcher_pid_file(aid, self.cfg_path.parent)
        unrelated = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
        try:
            pid_file.write_text(f"{unrelated.pid}\n", encoding="utf-8")
            with _claim_watcher_slot(aid, self.cfg_path.parent) as claimed_path:
                self.assertEqual(claimed_path, pid_file)
                self.assertIsNone(unrelated.poll())
                self.assertEqual(pid_file.read_text(encoding="utf-8").strip(), str(os.getpid()))
                # Simulate a successor overwriting the PID file before we exit
                pid_file.write_text("999999\n", encoding="utf-8")
            self.assertTrue(pid_file.is_file())
            self.assertEqual(pid_file.read_text(encoding="utf-8").strip(), "999999")
        finally:
            unrelated.kill()
            unrelated.wait(timeout=5)

    def test_watch_delivers_in_flight_message_when_sigterm_arrives(self) -> None:
        stop_event = threading.Event()
        expected = [{"id": 42, "from_agent": "claude@test", "body": "In-flight message"}]

        class _InFlightClient:
            def watch_messages(self, **_kwargs: object) -> dict[str, object]:
                stop_event.set()  # simulate SIGTERM arriving during the HTTP call
                return {"messages": expected, "missed": {}}

        msgs = watch_once(
            client_type="antigravity",
            agent_id="antigravity@test:inflight",
            poll_interval=0.2,
            config_path=str(self.cfg_path),
            client=_InFlightClient(),  # type: ignore[arg-type]
            stop_event=stop_event,
            missed={},
        )
        self.assertEqual(msgs, expected)

    def test_watch_process_check_verifies_agent_id_when_present(self) -> None:
        with mock.patch(
            "agent_bus.watch._proc_arguments",
            return_value=["python3", "/home/u/.local/bin/agent-bus-watch", "--agent-id", "antigravity@h:other"],
        ):
            self.assertFalse(_is_agent_bus_watch_process(12345, agent_id="antigravity@h:mine"))
            self.assertTrue(_is_agent_bus_watch_process(12345, agent_id="antigravity@h:other"))
        with mock.patch(
            "agent_bus.watch._proc_arguments",
            return_value=["python3", "/home/u/.local/bin/agent-bus-watch", "--agent-id=antigravity@h:other"],
        ):
            self.assertFalse(_is_agent_bus_watch_process(12345, agent_id="antigravity@h:mine"))
            self.assertTrue(_is_agent_bus_watch_process(12345, agent_id="antigravity@h:other"))
        with mock.patch(
            "agent_bus.watch._proc_arguments",
            return_value=["python3", "/home/u/.local/bin/agent-bus-watch", "--timeout", "3600"],
        ):
            self.assertTrue(_is_agent_bus_watch_process(12345, agent_id="antigravity@h:mine"))

    @unittest.skipUnless(Path("/proc/self/fd").is_dir(), "requires /proc")
    def test_requests_do_not_leak_database_connections(self) -> None:
        def open_db_files() -> int:
            count = 0
            for fd in Path("/proc/self/fd").iterdir():
                with contextlib.suppress(OSError):
                    count += os.readlink(fd).startswith(str(self.db_path))
            return count

        client = AgentBusClient(config_path=str(self.cfg_path))
        gc.disable()  # a leak must not be hidden by a garbage collection
        try:
            for _ in range(50):
                client.list_agents()
                client.take_messages("claude@leak-test")
                client.fetch_wake_pending(hostname="leak-test")
            leaked = open_db_files()
        finally:
            gc.enable()
        self.assertLessEqual(leaked, 3)


if __name__ == "__main__":
    unittest.main()
