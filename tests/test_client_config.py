"""Tests of the edits made to the configuration files of the clients, which belong to the user."""

from __future__ import annotations

import contextlib
import io
import json
import tempfile
import tomllib
import unittest
from pathlib import Path

from agent_bus.client_config import CLIENTS, configure_codex

BIN = Path("/home/someone/.local/bin")


class ClientConfigTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.enterContext(contextlib.redirect_stdout(io.StringIO()))

    def files(self) -> dict[str, str]:
        return {str(p.relative_to(self.dir)): p.read_text() for p in self.dir.rglob("*") if p.is_file()}

    def test_a_second_run_changes_nothing(self) -> None:
        for name, configure in CLIENTS.items():
            with self.subTest(name):
                configure(self.dir, BIN)
                first = self.files()
                self.assertIn("agent-bus-mcp", "".join(first.values()))
                configure(self.dir, BIN)
                self.assertEqual(self.files(), first)

    def test_a_file_that_is_not_an_object_is_never_overwritten(self) -> None:
        names = {
            "antigravity": "mcp_config.json",
            "claude": ".claude.json",
            "codex": "hooks.json",
            "copilot": "mcp-config.json",
        }
        for client, name in names.items():
            for text in ("{bad", "[]"):
                with self.subTest(client=client, text=text):
                    (self.dir / name).write_text(text)
                    with self.assertRaises((json.JSONDecodeError, AttributeError)):
                        CLIENTS[client](self.dir, BIN)
                    self.assertEqual((self.dir / name).read_text(), text)

    def test_claude_reports_a_new_conversation_at_once(self) -> None:
        CLIENTS["claude"](self.dir, BIN)
        hooks = json.loads((self.dir / ".claude/settings.json").read_text())["hooks"]
        self.assertEqual(sorted(hooks), ["PostToolUse", "PreToolUse", "SessionStart", "Stop", "UserPromptSubmit"])

    def test_claude_says_which_conversation_calls(self) -> None:
        CLIENTS["claude"](self.dir, BIN)
        (entry,) = json.loads((self.dir / ".claude/settings.json").read_text())["hooks"]["PreToolUse"]
        self.assertIn("agent-bus-call-hook", entry["hooks"][0]["command"])
        self.assertRegex("mcp__agent-bus__bus_send_message", entry["matcher"])
        self.assertNotRegex("mcp__other__bus_send_message", entry["matcher"])

    def test_claude_keeps_the_other_hooks(self) -> None:
        path = self.dir / ".claude/settings.json"
        path.parent.mkdir()
        mine = {"matcher": "Bash", "hooks": [{"type": "command", "command": "mine"}]}
        path.write_text(json.dumps({"hooks": {"PreToolUse": [mine]}}))
        CLIENTS["claude"](self.dir, BIN)
        self.assertEqual(json.loads(path.read_text())["hooks"]["PreToolUse"][0], mine)

    def codex(self, text: str) -> dict[str, object]:
        path = self.dir / "config.toml"
        path.write_text(text)
        configure_codex(self.dir, BIN)
        return tomllib.loads(path.read_text())

    def test_codex_keeps_the_other_tables(self) -> None:
        config = self.codex('[mcp_servers.agent-bus]\ncommand = "old"\n[mcp_servers.mine]\ncommand = "x"\n')
        servers = config["mcp_servers"]
        assert isinstance(servers, dict)
        self.assertEqual(servers["mine"], {"command": "x"})
        self.assertEqual(servers["agent-bus"]["command"], str(BIN / "agent-bus-mcp"))
        self.assertEqual(config["features"], {"hooks": True})

    def test_codex_keeps_the_choice_of_the_user_about_hooks(self) -> None:
        self.assertEqual(self.codex("[features]\nhooks = false\n")["features"], {"hooks": False})
        self.assertEqual(self.codex("[features]\nother = true\n")["features"], {"hooks": True, "other": True})


if __name__ == "__main__":
    unittest.main()
