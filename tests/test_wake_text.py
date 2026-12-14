"""Tests of the text that wakes a session: whoever writes it, the hooks recognise it."""

from __future__ import annotations

import re
import subprocess
import sys
import unittest
from pathlib import Path

from agent_bus.session_state import WAKEABLE_CLIENTS
from agent_bus.wake_text import build_wake_prompt, is_wake_text, queued_message_ids

MESSAGE = {"id": 7, "from_agent": "claude@h:a", "to_agent": "x", "subject": "", "body": "Hello", "created_at": 0.0}


class WakeTextTest(unittest.TestCase):
    def test_the_text_of_every_client_is_recognised(self) -> None:
        for client in WAKEABLE_CLIENTS:
            with self.subTest(client):
                self.assertTrue(is_wake_text(build_wake_prompt(f"{client}@h:b", [MESSAGE], client)))

    def test_the_text_of_the_extension_is_recognised(self) -> None:
        source = Path(__file__).resolve().parent.parent / "vscode-extension" / "wake.js"
        found = re.search(r'WAKE_TEXT =\s*"([^"]+)"', source.read_text(encoding="utf-8"))
        assert found
        self.assertTrue(is_wake_text(found[1]))

    def test_the_words_of_the_user_are_not_a_wake_up(self) -> None:
        prompt = f"Look at this: {build_wake_prompt('codex@h:b', [MESSAGE], 'codex')}"
        self.assertFalse(is_wake_text(prompt))
        self.assertEqual(queued_message_ids(prompt), [])

    def test_hooks_do_not_load_the_wake_service(self) -> None:
        check = "import sys, agent_bus.hook; sys.exit('agent_bus.wake_daemon' in sys.modules)"
        root = Path(__file__).resolve().parent.parent
        self.assertEqual(subprocess.run([sys.executable, "-c", check], cwd=root, check=False).returncode, 0)


if __name__ == "__main__":
    unittest.main()
