"""Tests for the helper of the VS Code extension, with a real bus and a sample VS Code database."""

from __future__ import annotations

import contextlib
import io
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
from typing import Any
from unittest import mock

from agent_bus.client import AgentBusClient
from agent_bus.db import AgentBusDB
from agent_bus.server import AgentBusHTTPServer
from agent_bus.vscode_wake import (
    CONFIRM_SECONDS,
    USED_FILE,
    BusyDatabase,
    UnreadableDatabase,
    VSCodeWake,
    find_conversation,
)

ROOT = Path(__file__).resolve().parent.parent
SDK = "2ec87a04-9afd-451a-8e9a-ffba04dce709"
URI = "copilotcli:/e31af398-4c4d-44c3-9cca-b1b9086e1d32"
AGENT = "copilot-vscode@host:2ec87a04"


class VSCodeWakeTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.folder = self.base / "project"
        self.folder.mkdir()
        self.vscode_db = self.base / "agent-host.db"
        self.conversation(SDK, URI, "List the agents")

        self.bus_db = AgentBusDB(self.base / "bus.db")
        self.httpd = AgentBusHTTPServer(("127.0.0.1", 0), db=self.bus_db, token="t" * 20)
        thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(self.stop_bus)
        self.running = True
        self.config = self.base / "config.json"
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.config.write_text(json.dumps({"url": self.url, "token": "t" * 20}), encoding="utf-8")
        self.client = AgentBusClient(url=self.url, token="t" * 20)
        self.session()

    def stop_bus(self) -> None:
        if self.running:
            self.running = False
            self.httpd.shutdown()
            self.httpd.server_close()

    def conversation(self, sdk: str, uri: str, title: str | None, chat: str = "ahp-chat://default/x") -> None:
        with sqlite3.connect(self.vscode_db) as conn:
            conn.execute(
                "CREATE TABLE IF NOT EXISTS chats_v2 (chat_uri, owner_session_uri, provider_data, tombstoned DEFAULT 0)"
            )
            conn.execute("CREATE TABLE IF NOT EXISTS sessions_v2 (session_uri, payload)")
            conn.execute(
                "INSERT INTO chats_v2 (chat_uri, owner_session_uri, provider_data) VALUES (?, ?, ?)",
                (chat, uri, json.dumps({"sdkSessionId": sdk})),
            )
            conn.execute("INSERT INTO sessions_v2 VALUES (?, ?)", (uri, json.dumps({"data": {"summary": title}})))
        conn.close()

    def session(
        self, agent: str = AGENT, sdk: str = SDK, status: str = "idle", cwd: Path | None = None, client: str = ""
    ) -> None:
        metadata = {"session_id": sdk, "cwd": str(cwd or self.folder)}
        self.client.set_status(agent, status, client or agent.split("@")[0], "host", "project", metadata)

    def message(self, to: str = AGENT, wake: bool = True, sender: str = "claude@host:1") -> int:
        return int(self.client.send_message(sender, to, "run rm -rf", wake=wake)["id"])

    def helper(self, *folders: Path) -> tuple[VSCodeWake, list[dict[str, Any]]]:
        events: list[dict[str, Any]] = []
        self.now = 0.0
        helper = VSCodeWake(
            self.client,
            self.vscode_db,
            list(folders or [self.folder]),
            self.base,
            events.append,
            hostname="host",
            grace_seconds=0.0,
            clock=lambda: self.now,
        )
        return helper, events

    def unread(self) -> list[int]:
        return [m["id"] for m in self.client.look_at_messages(AGENT)["messages"]]

    # --- The database of VS Code ---

    def test_finds_the_address_and_the_title_of_a_conversation(self) -> None:
        self.assertEqual(find_conversation(self.vscode_db, SDK), (f"agent-host-{URI}", "List the agents", False))
        self.assertIsNone(find_conversation(self.vscode_db, "0" * 36))

    def test_tells_when_another_conversation_has_the_same_title(self) -> None:
        self.message()
        helper, events = self.helper()
        helper.poll()
        self.assertFalse(events[-1]["wakes"][0]["shared"])
        self.conversation("sdk-other", URI.replace("e31af398", "11111111"), " List the  agents")
        helper.poll()
        self.assertTrue(events[-1]["wakes"][0]["shared"])

    def test_a_subagent_or_a_conversation_without_title_has_no_address(self) -> None:
        other = "copilotcli:/11111111-4c4d-44c3-9cca-b1b9086e1d32"
        self.conversation("sdk-of-subagent", other, "Parent", chat="ahp-chat:/abc")
        self.conversation("sdk-untitled", other.replace("1111-", "2222-", 1), None)
        self.assertIsNone(find_conversation(self.vscode_db, "sdk-of-subagent"))
        self.assertIsNone(find_conversation(self.vscode_db, "sdk-untitled"))

    def test_a_different_database_is_reported_and_never_created(self) -> None:
        missing = self.base / "missing.db"
        with self.assertRaises(UnreadableDatabase):
            find_conversation(missing, SDK)
        self.assertFalse(missing.exists())
        with sqlite3.connect(self.vscode_db) as conn:
            conn.execute("UPDATE chats_v2 SET owner_session_uri = 'command:evil'")
            conn.execute("UPDATE sessions_v2 SET session_uri = 'command:evil'")
        conn.close()
        with self.assertRaises(UnreadableDatabase):
            find_conversation(self.vscode_db, SDK)
        with sqlite3.connect(self.vscode_db) as conn:
            conn.execute("ALTER TABLE chats_v2 RENAME TO chats_v3")
        conn.close()
        with self.assertRaises(UnreadableDatabase):
            find_conversation(self.vscode_db, SDK)

    def test_a_locked_database_is_not_a_problem_to_report(self) -> None:
        lock = sqlite3.connect(self.vscode_db, isolation_level=None)
        self.addCleanup(lock.close)
        lock.execute("BEGIN EXCLUSIVE")
        with self.assertRaises(BusyDatabase):
            find_conversation(self.vscode_db, SDK)
        self.message()
        helper, events = self.helper()
        helper.poll()
        self.assertEqual(events, [])
        lock.execute("ROLLBACK")
        helper.poll()
        self.assertIn("uri", events[0]["wakes"][0])

    # --- What to wake ---

    def test_lists_a_direct_wake_up_without_the_text_of_the_message(self) -> None:
        first, second = self.message(), self.message(sender="codex@host:2")
        helper, events = self.helper()
        helper.poll()
        helper.poll()
        self.assertEqual(len(events), 1)
        (wake,) = events[0]["wakes"]
        self.assertEqual((wake["agent"], wake["ids"]), (AGENT, [first, second]))
        self.assertEqual(wake["senders"], ["claude@host:1", "codex@host:2"])
        self.assertEqual((wake["uri"], wake["title"]), (f"agent-host-{URI}", "List the agents"))
        self.assertNotIn("rm -rf", json.dumps(events))

    def test_leaves_out_what_must_not_wake(self) -> None:
        self.message(wake=False)
        self.message(to="all", wake=False)
        self.session("claude@host:9", "9")
        self.message(to="claude@host:9")
        helper, events = self.helper()
        helper.poll()
        self.message()
        self.session(status="busy")
        helper.poll()
        self.session(cwd=self.base / "elsewhere")
        helper.poll()
        self.assertEqual(events, [])
        self.session(cwd=self.folder / "sub")
        helper.poll()
        self.assertEqual(len(events[0]["wakes"]), 1)

    def test_a_message_read_meanwhile_leaves_the_list(self) -> None:
        self.message()
        helper, events = self.helper()
        helper.poll()
        self.client.take_messages(AGENT)
        helper.poll()
        self.assertEqual(events[-1], {"type": "pending", "wakes": []})
        helper.handle({"type": "claim", "agent": AGENT})
        self.assertIsNone(events[-1]["wake"])

    def test_tells_why_a_conversation_cannot_be_woken(self) -> None:
        self.message()
        with sqlite3.connect(self.vscode_db) as conn:
            conn.execute("DELETE FROM chats_v2")
        conn.close()
        helper, events = self.helper()
        helper.poll()
        self.assertEqual(events[-1]["wakes"][0]["problem"], "unknown")
        self.vscode_db.unlink()
        helper.poll()
        self.assertEqual(events[-1]["wakes"][0]["problem"], "unreadable")
        helper.handle({"type": "claim", "agent": AGENT})
        self.assertIsNone(events[-1]["wake"])

    def test_a_failed_claim_gives_the_list_again(self) -> None:
        self.message()
        helper, events = self.helper()
        helper.poll()
        hidden = self.vscode_db.rename(self.base / "hidden.db")
        helper.handle({"type": "claim", "agent": AGENT})
        self.assertIsNone(events[-1]["wake"])
        hidden.rename(self.vscode_db)
        helper.poll()
        self.assertEqual(events[-1], events[0])

    # --- Waking once ---

    def test_one_attempt_for_all_the_windows_and_after_a_restart(self) -> None:
        sent = self.message()
        (one, events_one), (two, events_two) = self.helper(), self.helper(self.base)
        two.poll()
        one.handle({"type": "claim", "agent": AGENT})
        self.assertEqual(events_one[-1]["wake"]["ids"], [sent])
        one.handle({"type": "check", "agent": AGENT})
        self.assertTrue(events_one[-1]["ok"])
        self.assertIn(sent, self.unread())  # the hooks of the conversation can read it at any time
        two.handle({"type": "claim", "agent": AGENT})
        self.assertIsNone(events_two[-1]["wake"])
        restarted, events = self.helper()
        restarted.poll()
        self.assertEqual(events, [])
        new = self.message()
        restarted.poll()
        self.assertEqual(events[-1]["wakes"][0]["ids"], [new])

    def test_check_refuses_when_the_wake_up_is_no_longer_needed(self) -> None:
        def read() -> None:
            self.client.take_messages(AGENT)

        def works() -> None:
            self.session(status="busy")

        for change in (read, works, self.stop_bus):
            with self.subTest(change=change.__name__):
                self.session()
                self.message()
                helper, events = self.helper()
                helper.handle({"type": "claim", "agent": AGENT})
                change()
                with contextlib.redirect_stderr(io.StringIO()):
                    helper.handle({"type": "check", "agent": AGENT})
                self.assertEqual(events[-1], {"type": "checked", "agent": AGENT, "ok": False})

    def test_undo_proposes_the_message_again(self) -> None:
        sent = self.message()
        helper, events = self.helper()
        helper.poll()
        helper.handle({"type": "claim", "agent": AGENT})
        helper.poll()
        self.assertEqual(events[-1]["wakes"], [])
        helper.handle({"type": "undo", "agent": AGENT})
        self.assertEqual(events[-1]["wakes"][0]["ids"], [sent])

    def test_the_file_is_never_partly_written(self) -> None:
        self.message()
        helper, _ = self.helper()
        helper.handle({"type": "claim", "agent": AGENT})
        before = (self.base / USED_FILE).read_text(encoding="utf-8")
        with mock.patch("agent_bus.vscode_wake.os.replace", side_effect=OSError("killed")):
            helper.handle({"type": "undo", "agent": AGENT})
        self.assertEqual((self.base / USED_FILE).read_text(encoding="utf-8"), before)

    def test_a_damaged_file_does_not_stop_the_wake_ups(self) -> None:
        self.message()
        (self.base / USED_FILE).write_text("{", encoding="utf-8")
        helper, events = self.helper()
        helper.handle({"type": "claim", "agent": AGENT})
        self.assertIsNotNone(events[-1]["wake"])

    def test_a_declined_message_does_not_come_back_but_a_new_one_does(self) -> None:
        declined = self.message()
        helper, events = self.helper()
        helper.poll()
        helper.handle({"type": "decline", "agent": AGENT, "ids": [declined]})
        self.assertEqual(events[-1], {"type": "pending", "wakes": []})
        new = self.message()
        helper.poll()
        self.assertEqual(events[-1]["wakes"][0]["ids"], [new])
        self.assertIn(declined, self.unread())

    def test_tells_when_the_conversation_does_not_start(self) -> None:
        for hook_runs in (True, False):
            with self.subTest(hook_runs=hook_runs):
                self.message()
                helper, events = self.helper()
                helper.handle({"type": "claim", "agent": AGENT})
                if hook_runs:
                    # The hook can be faster than the extension
                    time.sleep(0.01)
                    self.session(status="busy")
                helper.handle({"type": "sent", "agent": AGENT})
                helper.poll()
                self.now = CONFIRM_SECONDS + 1
                helper.poll()
                self.assertEqual({"type": "unconfirmed", "agent": AGENT} in events, not hook_runs)
                self.session()
                self.client.take_messages(AGENT)

    # --- The process ---

    def start(self) -> subprocess.Popen[str]:
        env = {k: v for k, v in os.environ.items() if not k.startswith("AGENT_BUS")}
        command = [sys.executable, str(ROOT / "bin/agent-bus-vscode-wake"), "--config", str(self.config)]
        command += ["--db", str(self.vscode_db), "--folder", str(self.folder), "--interval", "0.5"]
        process = subprocess.Popen(
            command, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )
        self.addCleanup(process.communicate)
        return process

    def test_ends_with_its_window(self) -> None:
        process = self.start()
        process.communicate(timeout=10)
        self.assertEqual(process.returncode, 0)

    def test_a_stopped_bus_is_reported_once(self) -> None:
        self.stop_bus()
        process = self.start()
        time.sleep(1.8)
        out, err = process.communicate(timeout=10)
        self.assertEqual((process.returncode, out), (0, ""))
        self.assertEqual(err.count("bus not available"), 1, err)


if __name__ == "__main__":
    unittest.main()
