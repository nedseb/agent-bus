"""A malformed request must not stop the MCP process: the agent would lose the bus for the rest of its session."""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

from agent_bus.mcp_server import MCPBusServer

ROOT = Path(__file__).resolve().parent.parent


class FakeBus:
    """Record the calls; every inbox is empty."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def take_messages(self, _agent_id: str, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("inbox", kwargs))
        return {"messages": []}

    def list_messages(self, **kwargs: Any) -> list[Any]:
        self.calls.append(("history", kwargs))
        return []

    def send_message(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(("send", kwargs))
        return {"id": 1, "from_agent": "codex@h", "to_agent": kwargs["to_agent"]}


class MalformedArgumentsTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.config = Path(folder.name) / "config.json"
        self.config.write_text(json.dumps({"url": "http://127.0.0.1:9", "token": "x"}), encoding="utf-8")
        self.bus = FakeBus()
        self.server = MCPBusServer("codex", config_path=str(self.config), client=self.bus)  # type: ignore[arg-type]

    def call(self, tool: str, arguments: Any) -> dict[str, Any]:
        params = {"name": tool, "arguments": arguments, "_meta": {"sessionId": "0a1b2c3d"}}
        response = self.server.handle_request({"id": 1, "method": "tools/call", "params": params})
        assert response is not None
        result: dict[str, Any] = response["result"]
        return result

    def test_a_malformed_number_is_refused_by_name(self) -> None:
        send = {"to": "claude@h", "body": "x"}
        cases: list[tuple[str, dict[str, Any], str]] = [
            ("bus_check_inbox", {"limit": "many"}, "limit"),
            ("bus_history", {"limit": [5]}, "limit"),
            ("bus_history", {"limit": float("inf")}, "limit"),
            ("bus_wait_for_message", {"timeout_seconds": "30s"}, "timeout_seconds"),
            ("bus_send_message", {**send, "reply_to": "the last one"}, "reply_to"),
            ("bus_send_message", {**send, "reply_to": True}, "reply_to"),
        ]
        for tool, arguments, name in cases:
            with self.subTest(tool=tool, arguments=arguments):
                result = self.call(tool, arguments)
                self.assertTrue(result.get("isError"))
                self.assertIn(f"`{name}` must be an integer", result["content"][0]["text"])
        self.assertEqual(self.bus.calls, [])

    def test_null_or_empty_means_the_default(self) -> None:
        self.call("bus_check_inbox", {"limit": None})
        self.call("bus_history", {"limit": ""})
        self.call("bus_send_message", {"to": "claude@h", "body": "x", "reply_to": ""})
        inbox, history, sent = (kwargs for _, kwargs in self.bus.calls)
        self.assertEqual((inbox["limit"], history["limit"], sent["reply_to"]), (50, 20, None))

    def test_a_number_written_as_text_is_accepted(self) -> None:
        self.call("bus_check_inbox", {"limit": "5"})
        self.call("bus_send_message", {"to": "claude@h", "body": "x", "reply_to": "12"})
        self.assertEqual((self.bus.calls[0][1]["limit"], self.bus.calls[1][1]["reply_to"]), (5, 12))

    def test_arguments_must_be_an_object(self) -> None:
        self.assertTrue(self.call("bus_history", ["limit"]).get("isError"))

    def test_an_unexpected_error_is_reported_to_the_agent(self) -> None:
        errors = io.StringIO()
        with (
            mock.patch.object(self.bus, "list_messages", side_effect=RuntimeError("broken")),
            contextlib.redirect_stderr(errors),
        ):
            result = self.call("bus_history", {})
        self.assertTrue(result.get("isError"))
        self.assertIn("RuntimeError: broken", result["content"][0]["text"])
        self.assertIn("Traceback", errors.getvalue())

    def test_the_process_survives(self) -> None:
        call = {"name": "bus_check_inbox", "arguments": {"limit": "many"}}
        requests: list[Any] = [
            {"id": 1, "method": "tools/call", "params": call},
            ["not", "an", "object"],
            {"id": 2, "method": "tools/call", "params": ["bus_history"]},
            {"id": 3, "method": "ping"},
        ]
        done = subprocess.run(
            [sys.executable, "-m", "agent_bus.mcp_server", "--client", "codex", "--config", str(self.config)],
            input="".join(json.dumps(request) + "\n" for request in requests),
            capture_output=True,
            text=True,
            timeout=30,
            cwd=ROOT,
            env={**os.environ, "HOME": str(self.config.parent)},
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual([json.loads(line).get("id") for line in done.stdout.splitlines()], [1, 2, 3])


if __name__ == "__main__":
    unittest.main()
