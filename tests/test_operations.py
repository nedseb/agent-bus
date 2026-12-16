"""Tests of the description of an operation: the tool's schema, the reading of its arguments and the route's body."""

from __future__ import annotations

import json
import unittest
from typing import Any
from unittest import mock

from agent_bus.client import AgentBusClient, AgentBusError
from agent_bus.mcp_server import MCPBusServer
from agent_bus.operations import SEND, BadArgument
from tests.test_mcp_arguments import FakeBus
from tests.test_topics import TopicServerTestCase

# The entry of bus_send_message before it was described once: agents must see the same schema
SEND_ENTRY: dict[str, Any] = {
    "name": "bus_send_message",
    "description": "Send a message to another agent (Antigravity, Claude Code, Codex, Copilot or OpenCode on any machine), to everyone in a topic, to every session, or to your user.",
    "inputSchema": {
        "type": "object",
        "required": ["to", "body"],
        "properties": {
            "to": {
                "type": "string",
                "description": "agent_id (from bus_list_agents), `#topic` (everyone in it), or `all`. Prefer a topic to `all`. Choose a session of the same folder or topic as the work; if none matches, ask your user rather than a session of another project. `user` is your user, who reads the web page: to answer what they wrote there, or for a question that can wait. It never gives an approval: ask for it in your own window.",
            },
            "body": {"type": "string", "description": "Message content."},
            "subject": {"type": "string", "description": "Optional short subject line."},
            "reply_to": {
                "type": "integer",
                "description": "Message ID this message replies to. Always set it when you answer.",
            },
            "expects_reply": {
                "type": "string",
                "enum": ["no", "one", "everyone"],
                "description": "Set it whenever you need an answer, for example for a question or a review request: `one` reply is enough, or `everyone` when silence must not count as agreement, for example before using shared hardware. Default: no.",
            },
            "awaiting_user": {
                "type": "boolean",
                "description": "Set it on a reply (with reply_to) when you must wait for your user's approval before you can answer: the request stays open.",
            },
            "topic": {
                "type": "string",
                "description": "Optional topic a direct message is filed under. It does not change who receives it.",
            },
            "wake": {
                "type": "boolean",
                "description": "If true, request the target machine's agent-bus-wake daemon to wake up an idle recipient session (e.g. urgent board access request). Default: false.",
            },
        },
    },
}


def listed(client_type: str) -> dict[str, Any]:
    server = MCPBusServer(client_type, config_path="/nonexistent/config.json")
    tools = server.handle_request({"id": 1, "method": "tools/list", "params": {}})
    assert tools is not None
    entry: dict[str, Any] = next(t for t in tools["result"]["tools"] if t["name"] == "bus_send_message")
    return entry


class SchemaTest(unittest.TestCase):
    def test_agents_see_the_same_schema(self) -> None:
        self.assertEqual(json.dumps(listed("codex")), json.dumps(SEND_ENTRY))

    def test_a_client_that_says_who_calls_still_gets_its_argument(self) -> None:
        entry = listed("claude")
        properties = dict(entry["inputSchema"]["properties"])
        self.assertIn("conversation", properties)
        del properties["conversation"]
        entry = {**entry, "inputSchema": {**entry["inputSchema"], "properties": properties}}
        self.assertEqual(json.dumps(entry), json.dumps(SEND_ENTRY))


class ReadTest(unittest.TestCase):
    def test_to_and_body_are_required(self) -> None:
        for arguments in ({"to": "a"}, {"body": "x"}, {"to": " ", "body": "x"}, {"to": None, "body": "x"}):
            with self.subTest(arguments=arguments), self.assertRaises(BadArgument) as caught:
                SEND.read(arguments)
            self.assertEqual(str(caught.exception), "Both `to` and `body` are required.")

    def test_required_fields_are_checked_first(self) -> None:
        with self.assertRaises(BadArgument) as caught:
            SEND.read({"to": "", "body": "", "reply_to": "x"})
        self.assertEqual(str(caught.exception), "Both `to` and `body` are required.")

    def test_defaults(self) -> None:
        self.assertEqual(
            SEND.read({"to": " claude@h ", "body": " hi "}),
            {
                "to": "claude@h",
                "body": "hi",
                "subject": "",
                "reply_to": None,
                "expects_reply": "",
                "awaiting_user": False,
                "topic": "",
                "wake": False,
            },
        )

    def test_reply_to(self) -> None:
        read = lambda value: SEND.read({"to": "a", "body": "x", "reply_to": value})["reply_to"]  # noqa: E731
        self.assertEqual((read("12"), read(12), read(""), read(None)), (12, 12, None, None))
        for value in ("the last one", True, [5], float("inf")):
            with self.subTest(value=value), self.assertRaises(BadArgument) as caught:
                read(value)
            self.assertIn("`reply_to` must be an integer", str(caught.exception))

    def test_expects_reply(self) -> None:
        read = lambda value: SEND.read({"to": "a", "body": "x", "expects_reply": value})["expects_reply"]  # noqa: E731
        cases = {True: "one", False: "", "no": "", "NO": "", " One ": "one", "everyone": "everyone", None: "", "": ""}
        for value, expected in cases.items():
            with self.subTest(value=value):
                self.assertEqual(read(value), expected)
        with self.assertRaises(BadArgument) as caught:
            read("maybe")
        self.assertEqual(str(caught.exception), "expects_reply must be 'one' or 'everyone' (or empty).")

    def test_booleans_read_as_today(self) -> None:
        values = SEND.read({"to": "a", "body": "x", "wake": "yes", "awaiting_user": 0})
        self.assertEqual((values["wake"], values["awaiting_user"]), (True, False))

    def test_fields_it_does_not_name_are_ignored(self) -> None:
        values = SEND.read({"to": "a", "body": "x", "conversation": "0a1b", "anything": [1]})
        self.assertNotIn("conversation", values)
        self.assertNotIn("anything", values)


class PayloadTest(unittest.TestCase):
    def test_the_route_reads_what_the_payload_holds(self) -> None:
        values = SEND.read({"to": "#wiki", "body": "x", "reply_to": 3, "expects_reply": "everyone", "topic": "t"})
        payload = SEND.payload(values)
        self.assertEqual(payload["to_agent"], "#wiki")
        self.assertNotIn("to", payload)
        self.assertEqual(SEND.read_payload(payload), values)

    def test_every_field_is_sent_but_a_missing_reply_to(self) -> None:
        payload = SEND.payload(SEND.read({"to": "a", "body": "x"}))
        self.assertEqual(
            payload,
            {
                "to_agent": "a",
                "body": "x",
                "subject": "",
                "expects_reply": "",
                "awaiting_user": False,
                "topic": "",
                "wake": False,
            },
        )

    def test_the_route_ignores_the_sender_and_unknown_fields(self) -> None:
        body = {
            "from_agent": "claude@h:a",
            "to_agent": "#wiki",
            "body": "x",
            "client_type": "claude",
            "hostname": "h",
            "repo": "r",
            "wake_idle": True,
            "wake_keys": ["s"],
        }
        values = SEND.read_payload(body)
        self.assertEqual((values["to"], values["wake"]), ("#wiki", False))
        self.assertEqual(set(values), {f.name for f in SEND.fields})


class ToolTest(unittest.TestCase):
    def setUp(self) -> None:
        self.bus = FakeBus()
        self.server = MCPBusServer("codex", config_path="/nonexistent/config.json", client=self.bus)  # type: ignore[arg-type]

    def send(self, arguments: dict[str, Any]) -> dict[str, Any]:
        params = {"name": "bus_send_message", "arguments": arguments, "_meta": {"sessionId": "0a1b2c3d"}}
        response = self.server.handle_request({"id": 1, "method": "tools/call", "params": params})
        assert response is not None
        result: dict[str, Any] = response["result"]
        return result

    def test_the_tool_refuses_an_unknown_request_itself(self) -> None:
        result = self.send({"to": "claude@h", "body": "x", "expects_reply": "maybe"})
        self.assertTrue(result.get("isError"))
        self.assertEqual(result["content"][0]["text"], "expects_reply must be 'one' or 'everyone' (or empty).")
        self.assertEqual(self.bus.calls, [])

    def test_the_tool_keeps_its_texts(self) -> None:
        result = self.send({"to": "claude@h", "body": " "})
        self.assertEqual(result["content"][0]["text"], "Both `to` and `body` are required.")
        result = self.send({"to": "claude@h", "body": "x", "conversation": "0a1b2c3d"})
        self.assertEqual(result["content"][0]["text"], "Message #1 sent from `codex@h` to `claude@h`.")


class ClientTest(unittest.TestCase):
    def test_the_client_posts_the_same_body(self) -> None:
        client = AgentBusClient(url="http://127.0.0.1:9", token="x")
        reply = {"message": {"id": 4}, "warning": "Nobody"}
        with mock.patch.object(client, "_request", return_value=reply) as request:
            message = client.send_message(
                "claude@h:a", "#wiki", "x", reply_to=3, expects_reply="everyone", client_type="claude", hostname="h"
            )
            client.send_message("claude@h:a", "codex@h:b", "y", "A subject", 7, True)
            with self.assertRaises(TypeError):
                client.send_message("claude@h:a", "codex@h:b", "y", expect_reply="one")  # type: ignore[call-arg]
        self.assertEqual(message, {"id": 4, "warning": "Nobody"})
        (first, second) = request.call_args_list
        self.assertEqual(first.args, ("POST", "/api/messages"))
        self.assertEqual(
            first.kwargs["body"],
            {
                "from_agent": "claude@h:a",
                "to_agent": "#wiki",
                "body": "x",
                "subject": "",
                "wake": False,
                "client_type": "claude",
                "hostname": "h",
                "repo": "",
                "topic": "",
                "expects_reply": "everyone",
                "awaiting_user": False,
                "reply_to": 3,
            },
        )
        self.assertEqual(
            second.kwargs["body"],
            {
                "from_agent": "claude@h:a",
                "to_agent": "codex@h:b",
                "body": "y",
                "subject": "A subject",
                "wake": True,
                "client_type": "unknown",
                "hostname": "",
                "repo": "",
                "topic": "",
                "expects_reply": "",
                "awaiting_user": False,
                "reply_to": 7,
            },
        )
        with mock.patch.object(client, "_request", return_value=reply) as request:
            client.send_message("claude@h:a", "codex@h:b", "z")
        self.assertNotIn("reply_to", request.call_args.kwargs["body"])


class RouteTest(TopicServerTestCase):
    def setUp(self) -> None:
        super().setUp()
        for agent_id in ("claude@h:a", "codex@h:b"):
            self.bus.take_messages(agent_id, client_type=agent_id.split("@")[0], hostname="h", status="idle")
        self.bus.join_topic("claude@h:a", "wiki", create=True)

    def post(self, **fields: Any) -> dict[str, Any]:
        body = {"from_agent": "codex@h:b", "to_agent": "claude@h:a", "body": "hi", **fields}
        return self.bus._request("POST", "/api/messages", body=body)

    def refusal(self, **fields: Any) -> str:
        with self.assertRaises(AgentBusError) as caught:
            self.post(**fields)
        return str(caught.exception)

    def test_the_route_refuses_what_the_tool_refuses(self) -> None:
        self.assertIn("`reply_to` must be an integer", self.refusal(reply_to="the last one"))
        self.assertIn("`reply_to` must be an integer", self.refusal(reply_to=True))
        self.assertEqual(self.refusal(to_agent=""), "Both `to` and `body` are required.")
        self.assertEqual(self.refusal(from_agent=""), "from_agent, to_agent, and body are required")
        self.assertEqual(self.db.list_messages(agent_id="claude@h:a"), [])

    def test_a_payload_of_the_previous_version_is_accepted(self) -> None:
        question = self.post(
            subject="",
            wake=False,
            client_type="codex",
            hostname="h",
            repo="steamicc",
            topic="",
            expects_reply="one",
            awaiting_user=False,
        )["message"]
        reply = self.bus._request(
            "POST",
            "/api/messages",
            body={
                "from_agent": "claude@h:a",
                "to_agent": "codex@h:b",
                "body": "I ask my user",
                "subject": "",
                "wake": False,
                "client_type": "claude",
                "hostname": "h",
                "repo": "steamicc",
                "topic": "wiki",
                "expects_reply": "",
                "awaiting_user": True,
                "reply_to": question["id"],
            },
        )["message"]
        self.assertEqual((question["expects_reply"], reply["reply_to"]), ("one", question["id"]))
        self.assertTrue(reply["awaiting_user"])
        self.assertEqual(reply["topic"], "wiki")


if __name__ == "__main__":
    unittest.main()
