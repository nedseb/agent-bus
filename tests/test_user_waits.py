"""Decisions of the user that block a session: reporting, ending, hiding and showing them."""

from __future__ import annotations

import json
import time
from datetime import UTC, datetime
from typing import Any
from unittest import mock

from agent_bus.client import AgentBusError
from agent_bus.hook import run_hook
from agent_bus.identity import Identity
from agent_bus.mcp_server import TOOLS, MCPBusServer
from agent_bus.user_waits import seconds_since_user_wrote
from tests import test_web

SID = "0a1b2c3d-0000-4000-8000-000000000001"
OTHER = "0a1b2c3d-0000-4000-8000-000000000002"
WAKE = "[agent-bus] Automatic wake-up for `codex@h:a` (1 urgent message(s)):\n\n- #1"


def entry(text: str, kind: str = "human", ago: float = 0.0, **fields: Any) -> str:
    written = datetime.fromtimestamp(time.time() - ago, UTC).isoformat().replace("+00:00", "Z")
    content = [{"type": "text", "text": text}]
    return json.dumps(
        {"type": "user", "message": {"content": content}, "origin": {"kind": kind}, "timestamp": written, **fields}
    )


class WaitTestCase(test_web.WebTestCase):
    agent = "codex@h:a"

    def setUp(self) -> None:
        super().setUp()
        self.session(self.agent, SID)
        self.session("claude@h:b", OTHER)
        self.cookie = self.sign_in()
        self.transcript = self.base / "conversation.jsonl"

    def report(self, question: str = "May I merge?", agent: str = "") -> None:
        self.bus.set_user_wait(agent or self.agent, question)

    def waiting(self) -> dict[str, Any]:
        result: dict[str, Any] = self.state(self.cookie)["awaited"]
        return result

    def questions(self) -> list[str]:
        return [wait["question"] for wait in self.waiting()["waits"]]

    def hook(self, client: str, event: str, agent: str = "", **payload: Any) -> None:
        payload = {"hook_event_name": event, "session_id": SID, **payload}
        with mock.patch("agent_bus.hook.resolve_agent_id", return_value=agent or self.agent):
            run_hook(payload, client_type=client, config_path=str(self.config))

    def age(self, seconds: float) -> None:
        self.execute("UPDATE user_waits SET created_at = created_at - ?", seconds)
        self.execute("UPDATE agents SET last_seen = last_seen - ?", seconds)
        self.execute("UPDATE messages SET created_at = created_at - ?", seconds)


class ReportTest(WaitTestCase):
    def test_a_session_has_one_wait(self) -> None:
        self.assertEqual(self.waiting(), {"approvals": [], "waits": [], "messages": []})
        self.report()
        wait = self.waiting()["waits"][0]
        self.assertEqual((wait["agent"], wait["question"], wait["older"]), (self.agent, "May I merge?", False))
        self.assertTrue(self.state(self.cookie)["waiting"])
        self.report("Which name?")
        self.assertEqual(self.questions(), ["Which name?"])
        self.assertNotEqual(self.waiting()["waits"][0]["id"], wait["id"])  # so that it notifies again
        self.bus.set_user_wait(self.agent, "", done=True)
        self.assertEqual(self.questions(), [])

    def test_the_same_question_again_is_the_same_wait(self) -> None:
        self.report()
        self.age(60)
        before = self.waiting()["waits"]
        self.report()
        self.assertEqual(self.waiting()["waits"], before)

    def test_the_oldest_wait_comes_first(self) -> None:
        self.report("First")
        self.age(60)
        self.report("Second", "claude@h:b")
        self.assertEqual(self.questions(), ["First", "Second"])

    def test_a_question_is_one_short_line(self) -> None:
        self.report("a\nb" * 500)
        self.assertEqual(len(self.questions()[0]), 200)
        for question in ("", " \n"):
            with self.assertRaises(AgentBusError):
                self.report(question)

    def test_the_user_cannot_be_the_session(self) -> None:
        with self.assertRaises(AgentBusError):
            self.report(agent="user")

    def test_a_wait_follows_its_session(self) -> None:
        self.bus.set_user_wait("codex@h:new", "May I?")  # before its hooks gave its identifier
        self.db.touch_agent("codex@h:new", "codex", metadata_update={"session_id": "late"})
        self.db.register_agent("codex@h:renamed", "codex", "h", previous_id="codex@h:new")
        self.assertEqual([w["agent"] for w in self.waiting()["waits"]], ["codex@h:renamed"])
        self.bus.set_user_wait("codex@h:renamed", "", done=True)
        self.assertEqual(self.questions(), [])

    def test_a_name_that_becomes_another_session_takes_no_wait(self) -> None:
        self.session("codex@h:alias", SID, repo="")
        self.session("claude@h:quiet", "quiet", repo="")
        self.report("X")
        self.report("Y", "claude@h:quiet")
        self.db.touch_agent("codex@h:alias", "codex", metadata_update={"session_id": "quiet"})
        self.assertEqual(self.questions(), ["X", "Y"])
        self.assertEqual(self.waiting()["waits"][0]["agent"], self.agent)

    def test_a_wait_keeps_a_readable_name_when_its_name_is_taken(self) -> None:
        self.report("X")
        self.report("Y", "claude@h:b")
        self.db.touch_agent(self.agent, "codex", metadata_update={"session_id": OTHER})
        waits = [(w["question"], w["agent"], w["gone"]) for w in self.waiting()["waits"]]
        self.assertEqual(waits, [("X", self.agent, True), ("Y", self.agent, False)])
        self.assertEqual(self.questions(), ["X", "Y"])

    def test_a_wait_outlives_the_activity_of_its_session(self) -> None:
        self.report()
        self.age(3600)
        self.assertEqual((self.state(self.cookie)["waiting"], self.waiting()["waits"][0]["older"]), (True, False))
        self.age(86400)
        self.assertEqual((self.state(self.cookie)["waiting"], self.waiting()["waits"][0]["older"]), (False, True))

    def test_other_agents_see_the_block_and_not_the_question(self) -> None:
        self.report()
        agents = {a["agent_id"]: a for a in self.bus.list_agents()}
        self.assertEqual([agents[name]["waits_for_user"] for name in (self.agent, "claude@h:b")], [True, False])
        self.assertNotIn("merge", json.dumps(agents))

    def test_a_reply_that_waits_is_a_block_until_the_answer(self) -> None:
        request = self.bus.send_message("claude@h:b", self.agent, "Merge?", expects_reply="one")["id"]

        def blocked() -> bool:
            return next(bool(a["waits_for_user"]) for a in self.bus.list_agents() if a["agent_id"] == self.agent)

        self.assertFalse(blocked())
        self.session("antigravity@h:c", "third")
        self.bus.send_message(self.agent, "antigravity@h:c", "I ask", reply_to=request, awaiting_user=True)
        self.assertFalse(blocked())  # the session that asked was not told
        self.bus.send_message(self.agent, "claude@h:b", "I ask", reply_to=request, awaiting_user=True)
        self.assertTrue(blocked())
        self.bus.send_message(self.agent, "antigravity@h:c", "By the way", reply_to=request)
        self.assertTrue(blocked())
        self.bus.send_message(self.agent, "claude@h:b", "Yes", reply_to=request)
        self.assertFalse(blocked())

    def test_the_list_of_agents_and_the_page_agree_on_old_requests(self) -> None:
        self.session("antigravity@h:c", "third")
        self.db.join_topic(self.agent, "steamicc")
        ask = self.bus.send_message("claude@h:b", "#steamicc", "Ready?", expects_reply="everyone")["id"]
        self.bus.send_message(self.agent, "claude@h:b", "I ask", reply_to=ask, awaiting_user=True)
        self.age(90000)
        for approvals in (0, 1):
            blocked = [a["agent_id"] for a in self.bus.list_agents() if a["waits_for_user"]]
            self.assertEqual((len(self.waiting()["approvals"]), len(blocked)), (approvals, approvals))
            self.bus.send_message("antigravity@h:c", "claude@h:b", "Yes", reply_to=ask)


class EndTest(WaitTestCase):
    def test_the_prompt_of_the_user_ends_the_wait(self) -> None:
        for client, event in (
            ("codex", "UserPromptSubmit"),
            ("copilot-cli", "userPromptSubmitted"),
            ("copilot-vscode", "userPromptSubmitted"),
        ):
            with self.subTest(client=client):
                self.report()
                self.hook(client, event, prompt=WAKE)
                self.hook(client, event, prompt="[agent-bus] Another agent is waiting for an answer.")
                self.hook(client, event)
                self.hook(client, "PostToolUse", prompt="yes")
                self.assertEqual(self.questions(), ["May I merge?"])
                self.hook(client, event, prompt="yes")
                self.assertEqual(self.questions(), [])

    def test_other_clients_never_end_it(self) -> None:
        self.report()
        for client in ("antigravity", "opencode"):
            self.hook(client, "UserPromptSubmit", prompt="yes")
        self.assertEqual(self.questions(), ["May I merge?"])

    def claude(self, *entries: str, event: str = "PostToolUse") -> None:
        self.transcript.write_text("\n".join(entries) + "\n", encoding="utf-8")
        self.hook("claude", event, transcript_path=str(self.transcript), prompt="yes")

    def test_claude_says_who_wrote(self) -> None:
        self.report()
        self.age(60)
        asked = entry("Please merge", ago=120)
        self.claude(asked)
        self.claude(asked, entry("<task-notification>", "task-notification"))
        self.claude(asked, entry("Hello", "peer"))
        self.claude(asked, entry(WAKE))
        self.claude(asked, entry("Hello", origin={"kind": "peer", "from": "human"}))
        self.claude(asked, json.dumps({"type": "user", "message": {"content": 'a "human" text'}}))
        self.assertEqual(self.questions(), ["May I merge?"])
        self.claude(asked, entry("yes", ago=5), entry("<task-notification>", "task-notification"))
        self.assertEqual(self.questions(), [])

    def test_claude_at_the_end_of_a_turn(self) -> None:
        self.report()
        self.age(60)
        self.claude(entry("yes", ago=5), event="Stop")
        self.assertEqual(self.questions(), [])

    def test_a_question_asked_after_the_answer_stays(self) -> None:
        answer = entry("yes", ago=5)
        self.report("And now, may I publish?")
        self.claude(answer)
        self.assertEqual(self.questions(), ["And now, may I publish?"])

    def test_only_the_session_of_the_user_is_concerned(self) -> None:
        self.report()
        self.report("Other?", "claude@h:b")
        self.hook("codex", "UserPromptSubmit", prompt="yes")
        self.assertEqual(self.questions(), ["Other?"])

    def test_the_request_waits_for_the_agent_again(self) -> None:
        request = self.bus.send_message("claude@h:b", self.agent, "Merge?", expects_reply="one")["id"]
        self.bus.send_message(self.agent, "claude@h:b", "I ask", reply_to=request, awaiting_user=True)
        self.assertEqual(len(self.waiting()["approvals"]), 1)
        self.hook("codex", "UserPromptSubmit", prompt="yes")
        self.assertEqual(self.waiting(), {"approvals": [], "waits": [], "messages": []})
        message = self.state(self.cookie, f"all&open={request}")["open"]["messages"][0]
        self.assertEqual((message["status"]["state"], message["status"]["read"]), ("waiting", 1))
        self.assertNotIn('"awaiting_user": true', json.dumps(self.state(self.cookie, f"all&open={request}")))
        self.assertFalse(any(m["awaiting_user"] for m in self.bus.list_messages(self.agent)))

    def test_unexpected_files_and_values_end_nothing(self) -> None:
        self.assertIsNone(seconds_since_user_wrote("claude", "PostToolUse", {}))
        self.assertIsNone(seconds_since_user_wrote("claude", "PostToolUse", {"transcript_path": str(self.base)}))
        self.transcript.write_text(entry("yes", timestamp="soon") + "\n" + entry("yes", timestamp=None) + "\n")
        payload = {"transcript_path": str(self.transcript)}
        self.assertIsNone(seconds_since_user_wrote("claude", "PostToolUse", payload))
        self.assertIsNone(seconds_since_user_wrote("codex", "UserPromptSubmit", {"prompt": ["yes"]}))
        self.report()
        for value in ("", "x", "nan", "-5", "inf"):
            self.request("GET", f"/api/inbox?agent_id={self.agent}", token=test_web.TOKEN, X_Agent_Bus_User_Wrote=value)
        self.assertEqual(self.questions(), ["May I merge?"])


class HideTest(WaitTestCase):
    def hide(self, **body: Any) -> int:
        return self.request("POST", "/web/hide", body, cookie=self.cookie).status

    def test_a_wait(self) -> None:
        self.report()
        wait = self.waiting()["waits"][0]["id"]
        self.report("Which name?")
        self.assertEqual(self.hide(wait=wait), 200)
        self.assertEqual(self.questions(), ["Which name?"])  # the one that replaced it was not seen
        self.assertEqual(self.hide(wait=self.waiting()["waits"][0]["id"]), 200)
        self.assertEqual(self.waiting(), {"approvals": [], "waits": [], "messages": []})
        self.assertEqual(self.bus.take_messages(self.agent)["messages"], [])

    def test_an_approval(self) -> None:
        request = self.bus.send_message("claude@h:b", self.agent, "Merge?", expects_reply="one")["id"]
        hold = self.bus.send_message(self.agent, "claude@h:b", "I ask", reply_to=request, awaiting_user=True)["id"]
        self.assertEqual(self.hide(reply=request), 200)
        self.assertEqual(len(self.waiting()["approvals"]), 1)
        self.assertEqual(self.hide(reply=hold), 200)
        self.assertEqual(self.waiting()["approvals"], [])
        self.assertEqual(self.state(self.cookie)["conversations"][0]["group"], "running")

    def test_only_a_signed_in_browser(self) -> None:
        self.report()
        wait = self.waiting()["waits"][0]["id"]
        self.assertEqual(self.request("POST", "/web/hide", {"wait": wait}, token=test_web.TOKEN).status, 401)
        self.assertEqual(
            self.request("POST", "/web/hide", {"wait": wait}, cookie=self.cookie, origin="http://x").status, 403
        )
        for body in ({}, {"wait": "x"}, {"wait": [1]}):
            self.assertEqual(self.request("POST", "/web/hide", body, cookie=self.cookie).status, 400)
        self.assertEqual(self.questions(), ["May I merge?"])


class ToolTest(WaitTestCase):
    def call(self, name: str, **arguments: Any) -> tuple[str, bool]:
        with mock.patch("agent_bus.mcp_server.identify_caller", return_value=Identity(self.agent)):
            server = MCPBusServer("codex", config_path=str(self.config), scope_key="x")
            reply = server.handle_request(
                {"id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
            )
        assert reply is not None
        return reply["result"]["content"][0]["text"], bool(reply["result"].get("isError"))

    def test_report_and_end(self) -> None:
        text, error = self.call("bus_waiting_for_user", question="May I merge?")
        self.assertFalse(error)
        self.assertIn("in your own window", text)
        self.assertIn("ever an approval", text)
        self.assertEqual(self.questions(), ["May I merge?"])
        self.assertRegex(self.call("bus_list_agents")[0], r"\(codex@\S+, [a-z ]+, waits for its user\)")
        text, error = self.call("bus_waiting_for_user", done=True)
        self.assertFalse(error)
        self.assertEqual(self.questions(), [])
        self.assertNotIn("waits for its user", self.call("bus_list_agents")[0])

    def test_a_question_is_needed(self) -> None:
        self.assertTrue(self.call("bus_waiting_for_user")[1])

    def test_the_tool_works_without_a_session_known_before(self) -> None:
        self.execute("DELETE FROM agents")
        self.call("bus_waiting_for_user", question="May I merge?")
        self.assertEqual([w["agent"] for w in self.waiting()["waits"]], [self.agent])
        self.assertEqual(self.state(self.cookie)["agents"][self.agent]["client"], "codex")

    def test_instructions_never_suggest_an_approval(self) -> None:
        tools = {tool["name"]: json.dumps(tool) for tool in TOOLS}
        self.assertIn("cannot go on", tools["bus_waiting_for_user"])
        self.assertIn("review", tools["bus_send_message"])


del WaitTestCase  # only its subclasses are tests
