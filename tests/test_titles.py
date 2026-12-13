"""Titles of conversations: reading them on the machine of a session, sending them, and forgetting them."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from agent_bus.hook import run_hook
from agent_bus.titles import MAX_TITLE, clean_title, read_title
from tests.test_web import WebTestCase

SID = "0a1b2c3d-0000-4000-8000-000000000001"
OTHER = "0a1b2c3d-0000-4000-8000-000000000002"


class TitleFiles(WebTestCase):
    """A home folder with the files where each client keeps its titles."""

    def setUp(self) -> None:
        super().setUp()
        self.home = self.base / "home"
        self.home.mkdir()
        environment = {k: v for k, v in os.environ.items() if k not in ("CODEX_HOME", "COPILOT_HOME", "XDG_DATA_HOME")}
        patch = mock.patch.dict(os.environ, {**environment, "HOME": str(self.home)}, clear=True)
        patch.start()
        self.addCleanup(patch.stop)
        self.transcript = self.home / "conversation.jsonl"

    def write(self, path: str, text: str) -> Path:
        file = self.home / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")
        return file

    def lines(self, path: str, *entries: dict[str, Any]) -> None:
        self.write(path, "".join(json.dumps(entry) + "\n" for entry in entries))

    def database(self, path: str, table: str, key: str, *rows: tuple[str, str]) -> Path:
        file = self.home / path
        file.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(file)
        with conn:
            conn.execute(f"CREATE TABLE {table} ({key} TEXT, title TEXT)")
            conn.executemany(f"INSERT INTO {table} VALUES (?, ?)", rows)
        conn.close()
        return file

    def claude(self) -> str:
        return read_title("claude", SID, {"transcript_path": str(self.transcript)})


class ReadTitleTest(TitleFiles):
    def test_claude_uses_the_last_title(self) -> None:
        self.assertEqual(self.claude(), "")  # no file yet
        self.lines("conversation.jsonl", {"type": "user", "message": '"ai-title"'})
        self.assertEqual(self.claude(), "")
        first = {"type": "ai-title", "aiTitle": "First", "sessionId": SID}
        self.lines("conversation.jsonl", first, {**first, "aiTitle": "Second"}, {"type": "user"})
        self.assertEqual(self.claude(), "Second")

    def test_claude_prefers_the_title_that_the_user_chose(self) -> None:
        self.lines(
            "conversation.jsonl",
            {"type": "custom-title", "customTitle": "Mine", "sessionId": SID},
            {"type": "ai-title", "aiTitle": "Generated", "sessionId": SID},
        )
        self.assertEqual(self.claude(), "Mine")

    def test_claude_reads_only_the_end_of_a_huge_file(self) -> None:
        title = json.dumps({"type": "ai-title", "aiTitle": "Installer", "sessionId": SID}) + "\n"
        filler = json.dumps({"type": "user", "text": "é" * 1000}, ensure_ascii=False) + "\n"
        self.write("conversation.jsonl", filler * 10000 + title + '{"type":"ai-title","aiTi')
        start = time.perf_counter()
        self.assertEqual(self.claude(), "Installer")
        self.assertLess(time.perf_counter() - start, 0.2)
        self.write("conversation.jsonl", title + filler * 10000)
        self.assertEqual(self.claude(), "")

    def test_codex_uses_the_last_line_of_the_session(self) -> None:
        index = (
            {"id": SID, "thread_name": "Old"},
            {"id": SID, "thread_name": "Review of the installer"},
            {"id": OTHER, "thread_name": "Another"},
        )
        self.lines(".codex/session_index.jsonl", *index)
        self.assertEqual(read_title("codex", SID, {}), "Review of the installer")
        self.assertEqual(read_title("codex", "0a1b2c3d", {}), "")
        odd = {"id": SID, "thread_name": "One\u2028two"}
        self.write(".codex/session_index.jsonl", json.dumps(odd, ensure_ascii=False) + "\n")
        self.assertEqual(read_title("codex", SID, {}), "One two")
        self.lines("elsewhere/session_index.jsonl", {"id": SID, "thread_name": "Moved"})
        with mock.patch.dict(os.environ, {"CODEX_HOME": str(self.home / "elsewhere")}):
            self.assertEqual(read_title("codex", SID, {}), "Moved")

    def test_antigravity_looks_in_both_applications(self) -> None:
        table = ("conversation_summaries", "conversation_id")
        self.database(".gemini/antigravity/conversation_summaries.db", *table, (OTHER, "Editor"), (SID, ""))
        self.assertEqual(read_title("antigravity", SID, {}), "")
        self.database(".gemini/antigravity-cli/conversation_summaries.db", *table, (SID, "Terminal"))
        self.assertEqual(read_title("antigravity", SID, {}), "Terminal")
        self.assertEqual(read_title("antigravity", OTHER, {}), "Editor")

    def test_opencode(self) -> None:
        self.database(".local/share/opencode/opencode.db", "session_v2", "id", ("ses_1", "Parser"))
        self.assertEqual(read_title("opencode", "ses_1", {}), "Parser")
        self.assertEqual(read_title("opencode", "ses_2", {}), "")

    def test_copilot_writes_its_title_in_several_ways(self) -> None:
        samples = {
            "name: Check the tests\nuser_named: false\n": "Check the tests",
            "name: 'Check: it''s ready'\n": "Check: it's ready",
            "name: 'Check the\n  whole suite'\nuser_named: false\n": "Check the whole suite",
            'name: "Say \\"hi\\" \\u00e9"\n': 'Say "hi" é',
            "name: |-\n  First line\n  second line\nid: x\n": "First line second line",
            "id: x\nuser_named: false\n": "",
            "name:\nid: x\n": "",
            "other:\n  name: nested\n": "",
        }
        for content, title in samples.items():
            self.write(f".copilot/session-state/{SID}/workspace.yaml", content)
            for client in ("copilot-cli", "copilot-vscode"):
                with self.subTest(content=content, client=client):
                    self.assertEqual(read_title(client, SID, {}), title)

    def test_a_session_identifier_never_leaves_the_folder(self) -> None:
        self.write(".copilot/secret/workspace.yaml", "name: Secret\n")
        self.write(".copilot/session-state/x/workspace.yaml", "name: X\n")
        self.assertEqual(read_title("copilot-cli", "../secret", {}), "")

    def test_an_unexpected_file_is_no_title(self) -> None:
        database = ".local/share/opencode/opencode.db"
        self.write(database, "not a database")
        self.assertEqual(read_title("opencode", "ses_1", {}), "")
        (self.home / database).unlink()
        self.database(database, "renamed_table", "id", ("ses_1", "Parser"))
        self.assertEqual(read_title("opencode", "ses_1", {}), "")
        self.write("conversation.jsonl", '{"type":"ai-title","aiTitle":["x"]}\n["ai-title"]\n{"ai-title"\n')
        self.assertEqual(self.claude(), "")
        self.write(".codex/session_index.jsonl", f'"{SID}"\n{{"id":"{SID}"}}\n')
        self.assertEqual(read_title("codex", SID, {}), "")
        self.assertEqual(read_title("claude", SID, {"transcript_path": 12}), "")
        self.assertEqual(read_title("claude", SID, {"transcript_path": str(self.home)}), "")
        self.assertEqual(read_title("unknown", SID, {}), "")
        self.assertEqual(read_title("opencode", "", {}), "")

    def test_what_is_not_a_file_never_blocks(self) -> None:
        os.mkfifo(self.transcript)
        (self.home / ".codex").mkdir()
        os.mkfifo(self.home / ".codex/session_index.jsonl")
        folder = self.home / ".copilot/session-state" / SID
        folder.mkdir(parents=True)
        os.mkfifo(folder / "workspace.yaml")
        results: list[str] = []

        def read() -> None:
            results.extend([self.claude(), read_title("codex", SID, {}), read_title("copilot-cli", SID, {})])

        thread = threading.Thread(target=read, daemon=True)
        thread.start()
        thread.join(2)
        self.assertEqual(results, ["", "", ""])

    def test_a_file_replaced_by_a_pipe_never_blocks(self) -> None:
        os.mkfifo(self.transcript)
        results: list[str] = []
        with mock.patch.object(Path, "is_file", return_value=True):
            thread = threading.Thread(target=lambda: results.append(self.claude()), daemon=True)
            thread.start()
            thread.join(2)
        self.assertEqual(results, [""])

    def test_a_locked_database_is_no_title(self) -> None:
        file = self.database(".local/share/opencode/opencode.db", "session_v2", "id", ("ses_1", "Parser"))
        conn = sqlite3.connect(file, isolation_level=None)
        self.addCleanup(conn.close)
        conn.execute("BEGIN EXCLUSIVE")
        start = time.perf_counter()
        self.assertEqual(read_title("opencode", "ses_1", {}), "")
        self.assertLess(time.perf_counter() - start, 0.5)

    def test_titles_fit_on_one_short_line(self) -> None:
        self.assertEqual(clean_title("  a\n\tb\x00\x1b[31m\u202ec \ud800"), "a b[31mc")
        self.assertEqual(clean_title("x" * MAX_TITLE), "x" * MAX_TITLE)
        self.assertEqual(clean_title("x" * 5000), "x" * (MAX_TITLE - 1) + "…")
        self.assertEqual(clean_title(None), "")
        self.assertEqual(clean_title(["x"]), "")


class SendTitleTest(TitleFiles):
    agent = "codex@h:a"

    def hook(self, event: str = "PostToolUse", sid: str = SID) -> dict[str, Any]:
        payload = {"hook_event_name": event, "session_id": sid, "cwd": str(self.home)}
        with mock.patch("agent_bus.hook.resolve_agent_id", return_value=self.agent):
            return run_hook(payload, client_type="codex", config_path=str(self.config))

    def title(self, text: str) -> None:
        self.lines(".codex/session_index.jsonl", {"id": SID, "thread_name": text})

    def known(self, agent_id: str = "") -> str:
        agent = self.state(self.sign_in())["agents"][agent_id or self.agent]
        return str(agent["title"])

    def test_the_bus_follows_the_title(self) -> None:
        self.hook()
        self.assertEqual(self.known(), "")
        self.title("First")
        self.hook()
        self.assertEqual(self.known(), "First")
        self.title("Renamed")
        self.hook("Stop")
        self.assertEqual(self.known(), "Renamed")

    def test_a_title_that_becomes_unreadable_is_kept(self) -> None:
        self.title("First")
        self.hook()
        (self.home / ".codex/session_index.jsonl").unlink()
        self.hook()
        self.hook("Stop")
        self.assertEqual(self.known(), "First")

    def test_titles_turned_off_are_forgotten(self) -> None:
        config = json.loads(self.config.read_text())
        for event in ("PostToolUse", "Stop"):
            with self.subTest(event=event):
                self.config.write_text(json.dumps(config))
                self.title("Private")
                self.hook()
                self.assertEqual(self.known(), "Private")
                self.config.write_text(json.dumps({**config, "share_titles": False}))
                self.hook(event)
                self.assertEqual(self.known(), "")
                self.assertNotIn("Private", str(self.execute("SELECT * FROM session_titles")))

    def test_the_title_is_forgotten_under_every_name_of_the_session(self) -> None:
        self.title("Private")
        self.hook()
        old, self.agent = self.agent, "codex@h:new"
        self.db.register_agent(self.agent, "codex", "h", metadata={"session_id": SID}, previous_id=old)
        self.assertEqual(self.known(), "Private")
        config = json.loads(self.config.read_text())
        self.config.write_text(json.dumps({**config, "share_titles": False}))
        self.hook()
        self.assertEqual((self.known(), self.known(old)), ("", ""))

    def test_another_session_under_the_same_name_does_not_keep_the_title(self) -> None:
        self.title("First")
        self.hook()
        self.hook(sid=OTHER)
        self.assertEqual(self.known(), "")

    def test_a_name_taken_over_does_not_bring_its_title(self) -> None:
        self.title("First")
        self.hook()
        self.execute("UPDATE agents SET last_seen = 0")
        self.session("codex@h:b", OTHER)
        agent = self.db.register_agent(self.agent, "codex", "h", previous_id="codex@h:b")
        self.assertEqual(self.known(), "")
        self.assertEqual(agent["metadata"], {"session_id": OTHER})  # nor its folder

    def test_a_session_keeps_its_title_when_it_takes_an_old_name_back(self) -> None:
        self.title("First")
        self.hook()
        self.db.register_agent("codex@h:new", "codex", "h", previous_id=self.agent)
        self.db.register_agent(self.agent, "codex", "h", previous_id="codex@h:new")
        self.assertEqual(self.known(), "First")

    def test_a_name_taken_over_by_a_session_still_without_identifier(self) -> None:
        self.title("First")
        self.hook()
        self.execute("UPDATE agents SET last_seen = 0, registered_at = 1, task = 'old task'")
        for previous in ("codex@h", "codex@h:unseen"):
            with self.subTest(previous=previous):
                if previous == "codex@h":
                    self.db.touch_agent(previous, "codex")
                self.db.register_agent(self.agent, "codex", "h", previous_id=previous)
                agent = self.state(self.sign_in())["agents"][self.agent]
                self.assertEqual((agent["session"], agent["title"], agent["task"]), (self.agent, "", ""))
                self.assertGreater(agent["since"], 1)
                self.execute("DELETE FROM agents")
                self.hook()
                self.execute("UPDATE agents SET last_seen = 0, registered_at = 1, task = 'old task'")

    def test_a_session_keeps_its_title_when_another_takes_its_old_name(self) -> None:
        self.title("First")
        self.hook()
        old = self.agent
        self.db.register_agent("codex@h:new", "codex", "h", previous_id=old)
        self.execute("UPDATE agents SET last_seen = 0")
        self.session("codex@h:b", OTHER)
        self.db.register_agent(old, "codex", "h", previous_id="codex@h:b")
        self.assertEqual((self.known("codex@h:new"), self.known(old)), ("First", ""))

    def test_an_old_name_does_not_bring_an_old_title_back(self) -> None:
        self.title("Old")
        self.hook()
        old, self.agent = self.agent, "codex@h:new"
        self.db.register_agent(self.agent, "codex", "h", previous_id=old)
        self.title("New")
        self.hook()
        self.db.touch_agent(old, "codex")
        self.assertEqual((self.known(), self.known(old)), ("New", "New"))

    def test_titles_stay_out_of_the_log(self) -> None:
        self.title("Privé")
        self.hook()
        self.hook("Stop")
        self.assertEqual(self.known(), "Privé")
        self.title("Privé → 100%25")
        self.hook()
        self.assertEqual(self.known(), "Privé → 100%25")
        self.assertIn("/api/inbox", self.log.getvalue())
        self.assertNotIn("Priv", self.log.getvalue())

    def test_the_server_shortens_a_title_too(self) -> None:
        self.db.touch_agent(self.agent, "codex", title="a\nb" * 500)
        self.assertEqual(len(self.known()), MAX_TITLE)
        self.db.touch_agent(self.agent, "codex", title="c\nd")
        self.assertEqual(self.known(), "c d")

    def test_agents_do_not_see_titles(self) -> None:
        self.title("Private")
        self.hook()
        self.assertEqual(self.known(), "Private")
        self.assertNotIn("Private", json.dumps(self.bus.list_agents()))

    def test_messages_arrive_whatever_happens_to_the_title(self) -> None:
        self.hook()
        self.bus.send_message("claude@h:z", self.agent, "Hello")
        with mock.patch("agent_bus.titles._READERS", {"codex": mock.Mock(side_effect=RuntimeError)}):
            self.assertIn("Hello", json.dumps(self.hook()))


del TitleFiles, WebTestCase  # only their subclasses are tests


if __name__ == "__main__":
    unittest.main()
