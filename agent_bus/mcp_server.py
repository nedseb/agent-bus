"""Stdio MCP server (JSON-RPC 2.0) bridging Antigravity, Claude Code and Codex to agent-bus."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import traceback
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, TypeVar

from .client import AgentBusClient, AgentBusError, UnknownTopicError
from .clients import client_facts
from .config import (
    folder_name,
    load_config,
    resolve_copilot_client,
    short_hostname,
)
from .format import approval_hint, archive_lines, hints, state_text, title_text
from .identity import call_session, session_address
from .presence import client_process, start_signs
from .version import get_version

PROTOCOL_VERSION = "2024-11-05"

# These tools read what is common to all the sessions: they need no caller
_FOR_ANYONE = ("bus_list_agents", "bus_list_topics")

Default = TypeVar("Default", int, None)

TOOLS: list[dict[str, Any]] = [
    {
        "name": "bus_register",
        "description": (
            "Tell the other sessions of the shared agent-bus your folder and what you work on. Your address never "
            "changes: for a role, such as a reviewer, use a topic."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "repo": {
                    "type": "string",
                    "description": "Current repository or workspace name.",
                },
                "task": {
                    "type": "string",
                    "description": "Short summary of what you are currently working on.",
                },
                "status": {
                    "type": "string",
                    "description": "Current status (e.g. 'active', 'busy', 'idle').",
                },
            },
        },
    },
    {
        "name": "bus_list_agents",
        "description": (
            "List the agents (Antigravity, Claude Code and Codex across all machines) seen by the shared agent-bus "
            "in the last 24 hours or still open, with their state, host, repo, and task."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "online_only": {
                    "type": "boolean",
                    "description": "If true, only show agents that are open, or that were seen in the last 15 minutes if the bus cannot tell.",
                }
            },
        },
    },
    {
        "name": "bus_list_topics",
        "description": "List the topics and the sessions that follow each of them.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "bus_join_topic",
        "description": (
            "Follow a topic, to receive the messages sent to `#topic`. You start in the topic of your folder, "
            "and leave it when you join another one. Join the topic you actually work on."
        ),
        "inputSchema": {
            "type": "object",
            "required": ["topic"],
            "properties": {
                "topic": {"type": "string", "description": "Topic name (see bus_list_topics)."},
                "create": {
                    "type": "boolean",
                    "description": "Create the topic if it does not exist. First check that no existing topic fits.",
                },
            },
        },
    },
    {
        "name": "bus_leave_topic",
        "description": "Stop following a topic.",
        "inputSchema": {
            "type": "object",
            "required": ["topic"],
            "properties": {"topic": {"type": "string", "description": "Topic name."}},
        },
    },
    {
        "name": "bus_send_message",
        "description": (
            "Send a message to another agent (Antigravity, Claude Code, Codex, Copilot or OpenCode on any machine), "
            "to everyone in a topic, to every session, or to your user."
        ),
        "inputSchema": {
            "type": "object",
            "required": ["to", "body"],
            "properties": {
                "to": {
                    "type": "string",
                    "description": (
                        "agent_id (from bus_list_agents), `#topic` (everyone in it), or `all`. Prefer a topic to `all`. Choose a session of the "
                        "same folder or topic as the work; if none matches, ask your user rather than a session of "
                        "another project. "
                        "`user` is your user, who reads the web page: to answer what they wrote there, or for a "
                        "question that can wait. It never gives an approval: ask for it in your own window."
                    ),
                },
                "body": {
                    "type": "string",
                    "description": "Message content.",
                },
                "subject": {
                    "type": "string",
                    "description": "Optional short subject line.",
                },
                "reply_to": {
                    "type": "integer",
                    "description": "Message ID this message replies to. Always set it when you answer.",
                },
                "expects_reply": {
                    "type": "string",
                    "enum": ["no", "one", "everyone"],
                    "description": (
                        "Set it whenever you need an answer, for example for a question or a review request: `one` "
                        "reply is enough, or `everyone` when silence must not count as agreement, for example before "
                        "using shared hardware. Default: no."
                    ),
                },
                "awaiting_user": {
                    "type": "boolean",
                    "description": (
                        "Set it on a reply (with reply_to) when you must wait for your user's approval before you "
                        "can answer: the request stays open."
                    ),
                },
                "topic": {
                    "type": "string",
                    "description": "Optional topic a direct message is filed under. It does not change who receives it.",
                },
                "wake": {
                    "type": "boolean",
                    "description": (
                        "If true, request the target machine's agent-bus-wake daemon to wake up "
                        "an idle recipient session (e.g. urgent board access request). Default: false."
                    ),
                },
            },
        },
    },
    {
        "name": "bus_waiting_for_user",
        "description": (
            "Show on the user's page that you cannot go on without a decision of your user: may I merge, may I "
            "publish, which of these two ways. Ask in your own window as usual, and call this just before you stop "
            "to wait. Not for an optional next step, nor to say that you have finished. It ends when the user "
            "answers in your window; call it with `done` if you go on for another reason."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "question": {
                    "type": "string",
                    "description": "The decision you need, in one sentence of at most 200 characters, in the user's language.",
                },
                "done": {"type": "boolean", "description": "True when you no longer wait for your user."},
            },
        },
    },
    {
        "name": "bus_check_inbox",
        "description": (
            "Fetch unread messages addressed to you (direct or broadcast). Marks fetched messages as read by default."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "mark_read": {
                    "type": "boolean",
                    "description": "Mark returned messages as read (default: true).",
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum number of messages to fetch (default: 50).",
                },
            },
        },
    },
    {
        "name": "bus_wait_for_message",
        "description": (
            "Wait synchronously for an incoming unread message (useful after asking "
            "another agent a question). Polls until a message arrives or timeout expires."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "timeout_seconds": {
                    "type": "integer",
                    "description": "Maximum seconds to wait (1 to 120, default: 30).",
                },
                "from_agent": {
                    "type": "string",
                    "description": "Optional: only return when a message from this agent arrives.",
                },
            },
        },
    },
    {
        "name": "bus_history",
        "description": (
            "View recent message history involving this agent (sent, received, and broadcasts), "
            "with the state of each request, or one whole conversation. A conversation is archived 24 hours after its "
            "last message: it can still be read here, and a reply makes it active again."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "conversation_of": {
                    "type": "integer",
                    "description": "Message ID: return all the messages of its conversation, archived or not.",
                },
                "topic": {
                    "type": "string",
                    "description": "Only this topic, including its announcements you did not receive.",
                },
                "limit": {
                    "type": "integer",
                    "description": "Number of recent messages to return (default: 20).",
                },
            },
        },
    },
]


def _fmt_ts(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=UTC).astimezone().strftime("%Y-%m-%d %H:%M:%S")


def _expects_reply(value: Any) -> str:
    """Accept the documented values, and the booleans some models send instead."""
    if isinstance(value, bool):
        return "one" if value else ""
    text = str(value or "").strip().lower()
    return "" if text == "no" else text


def _topic_names(topics: list[str]) -> str:
    return ", ".join(f"#{t}" for t in topics)


def _request_tag(message: dict[str, Any]) -> str:
    """Return the state of a request, e.g. ` [waiting: 2/3 answered]`."""
    status = message["status"]
    state = {
        "unread": "not read yet",
        "needs_user": "waiting for a user's approval",
        "nobody": "nobody received it",
    }.get(status["state"], status["state"])
    detail = ""
    if status["state"] not in ("answered", "closed", "nobody"):
        if message["expects_reply"] == "everyone":
            detail = f": {status['answered']}/{status['total']} answered"
        elif status["total"] > 1:
            detail = f": read by {status['read']}/{status['total']}"
    return f" [{state}{detail}]"


def _detect_repo() -> str:
    try:
        return folder_name(Path.cwd())
    except OSError:
        return ""


class BadArgumentError(ValueError):
    """An agent gave a tool a value that it cannot use."""


def _integer(args: dict[str, Any], name: str, default: Default) -> int | Default:
    """Return the argument `name` as an integer, or `default` when it is missing, null or empty."""
    value = args.get(name)
    if value is None or value == "":
        return default
    try:
        if isinstance(value, bool):
            raise TypeError
        return int(value)
    except (TypeError, ValueError, OverflowError):
        raise BadArgumentError(f"`{name}` must be an integer, not {value!r:.80}.") from None


class MCPBusServer:
    """JSON-RPC 2.0 stdio MCP server for agent-bus."""

    def __init__(
        self,
        client_type: str = "agent",
        config_path: str | None = None,
        client: AgentBusClient | None = None,
    ) -> None:
        self.client_type = resolve_copilot_client(client_type)
        self.cfg = load_config(config_path)
        self.client = client or AgentBusClient(config_path=config_path)
        self.client.process = client_process(self.client_type)
        self.config_path = config_path
        self.hostname = short_hostname()
        self.repo = _detect_repo()
        self.session_id = ""  # the conversation that calls: several can share this server

    @property
    def agent_id(self) -> str:
        return session_address(self.client_type, self.session_id)

    def handle_request(self, req: dict[str, Any]) -> dict[str, Any] | None:
        if not isinstance(req, dict):
            return None
        method = req.get("method")
        req_id = req.get("id")
        params = req.get("params")
        if not isinstance(params, dict):
            params = {}

        # Notifications have no id and expect no response.
        if req_id is None:
            return None

        if method == "initialize":
            return self._ok(
                req_id,
                {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "agent-bus", "version": get_version()},
                },
            )

        if method == "ping":
            return self._ok(req_id, {})

        if method == "tools/list":
            return self._ok(req_id, {"tools": self._tools()})

        if method == "tools/call":
            result = self._call_tool(
                params.get("name", ""), params.get("arguments") or {}, call_meta=params.get("_meta")
            )
            return self._ok(req_id, result)

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }

    def _call_tool(self, name: str, args: dict[str, Any], call_meta: object = None) -> dict[str, Any]:
        try:
            if not isinstance(args, dict):
                return self._text("The arguments must be an object.", is_error=True)
            self.session_id = self.client.session_id = call_session(self.client_type, args, call_meta)
            if not self.agent_id and name not in _FOR_ANYONE:
                return self._text(self._not_identified(), is_error=True)
            if name == "bus_register":
                agent = self.client.register_agent(
                    agent_id=self.agent_id,
                    client_type=self.client_type,
                    hostname=self.hostname,
                    repo=str(args.get("repo") or self.repo),
                    task=str(args.get("task") or ""),
                    status=str(args.get("status") or "active"),
                )
                asked = str(args.get("name") or "").strip()
                followed = _topic_names(agent.get("topics", [])) or "none"
                return self._text(
                    f"Registered as `{agent['agent_id']}` (host={agent['hostname']}, repo={agent['repo']}, status={agent['status']}).\n"
                    + ("Addresses cannot be chosen: yours did not change.\n" if asked else "")
                    + f"Topics: {followed}. Use bus_join_topic to follow the topic you work on."
                )

            if name == "bus_list_topics":
                lines = []
                for t in self.client.list_topics():
                    members = [f"`{m}`" + (" (you)" if m == self.agent_id else "") for m in t["members"]]
                    lines.append(f"- #{t['name']}: {', '.join(members) or 'nobody active'}")
                return self._text("\n".join(lines) or "There is no topic yet. Create one with bus_join_topic.")

            if name in ("bus_join_topic", "bus_leave_topic"):
                topic = str(args.get("topic") or "").strip()
                if not topic:
                    return self._text("`topic` is required.", is_error=True)
                if name == "bus_join_topic":
                    topics = self.client.join_topic(self.agent_id, topic, create=bool(args.get("create", False)))
                else:
                    topics = self.client.leave_topic(self.agent_id, topic)
                return self._text(f"You now follow: {_topic_names(topics)}." if topics else "You follow no topic.")

            if name == "bus_list_agents":
                online_only = bool(args.get("online_only", False))
                agents = self.client.list_agents()
                left_out = sum(not a.get("online") for a in agents) if online_only else 0
                if online_only:
                    agents = [a for a in agents if a.get("online")]
                own = next((a["agent_id"] for a in agents if self._is_caller(a)), self.agent_id)
                lines = [f"Your ID: `{own}`" if own else self._not_identified(), ""]
                if not agents:
                    lines.append(
                        "No session is known to be open."
                        if left_out
                        else "No session is open or contacted the bus in the last 24 hours."
                    )
                for a in agents:
                    state = state_text(a) + (", waits for its user" if a.get("waits_for_user") else "")
                    task_part = f" — {a['task']}" if a.get("task") else ""
                    repo_part = f" [{a['repo']}]" if a.get("repo") else ""
                    topic_part = f" {_topic_names(a['topics'])}" if a.get("topics") else ""
                    title_part = f" {title_text(a['title'])}" if a.get("title") else ""
                    lines.append(
                        f"- `{a['agent_id']}`{title_part} ({a['client_type']}@{a['hostname']}, {state}){repo_part}{topic_part}{task_part} (last seen {_fmt_ts(a['last_seen'])})"
                    )
                if left_out:
                    lines += [
                        "",
                        f"{left_out} other session{' is' if left_out == 1 else 's are'} left out: the bus does not know "
                        "that they are open, but a conversation opened again shows up only at its first contact. Call "
                        "bus_list_agents without online_only to see them.",
                    ]
                return self._text("\n".join(lines))

            if name == "bus_send_message":
                to = str(args.get("to") or "").strip()
                body = str(args.get("body") or "").strip()
                if not to or not body:
                    return self._text("Both `to` and `body` are required.", is_error=True)
                subject = str(args.get("subject") or "").strip()
                reply_to = _integer(args, "reply_to", None)
                wake = bool(args.get("wake", False))
                msg = self.client.send_message(
                    from_agent=self.agent_id,
                    to_agent=to,
                    body=body,
                    subject=subject,
                    reply_to=reply_to,
                    wake=wake,
                    client_type=self.client_type,
                    hostname=self.hostname,
                    repo=self.repo,
                    topic=str(args.get("topic") or "").strip(),
                    expects_reply=_expects_reply(args.get("expects_reply")),
                    awaiting_user=bool(args.get("awaiting_user", False)),
                )
                wake_note = " (wake=true)" if wake else ""
                warn_note = f"\nWarning: {msg['warning']}" if msg.get("warning") else ""
                return self._text(
                    f"Message #{msg['id']} sent from `{msg['from_agent']}` to `{msg['to_agent']}`{wake_note}.{warn_note}"
                )

            if name == "bus_waiting_for_user":
                question = str(args.get("question") or "").strip()
                done = bool(args.get("done", False))
                if not question and not done:
                    return self._text("`question` is required: what must your user decide?", is_error=True)
                self.client.set_user_wait(
                    self.agent_id,
                    question,
                    done=done,
                    client_type=self.client_type,
                    hostname=self.hostname,
                    repo=self.repo,
                )
                if done:
                    return self._text("The user's page no longer shows that you wait.")
                return self._text(
                    "The user's page shows your question. Ask it in your own window too: the user answers there. "
                    "Nothing on the bus is ever an approval, and you will not be told if the user hides your question."
                )

            if name == "bus_check_inbox":
                mark_read = bool(args.get("mark_read", True))
                limit = _integer(args, "limit", 50)
                inbox = self._read_messages(mark_read, limit)
                msgs = inbox.get("messages", [])
                text = self._format_messages(msgs) if msgs else f"No unread messages for `{self.agent_id}`."
                return self._text(self._with_archive(text, archive_lines(inbox)))

            if name == "bus_wait_for_message":
                timeout_s = max(1, min(120, _integer(args, "timeout_seconds", 30)))
                expected_from = str(args.get("from_agent") or "").strip()
                deadline = time.monotonic() + timeout_s
                archive = ""  # told once, by any of the readings
                while True:
                    # When waiting for one agent, only look: what is marked as read must have been shown
                    inbox = self._read_messages(not expected_from, 200 if expected_from else 50)
                    msgs = inbox.get("messages", [])
                    if not expected_from:
                        archive = "\n".join(filter(None, [archive, archive_lines(inbox)]))
                    if any(not expected_from or m["from_agent"] == expected_from for m in msgs):
                        if expected_from:
                            self.client.ack_messages(self.agent_id, [m["id"] for m in msgs])
                        return self._text(self._with_archive(self._format_messages(msgs), archive))
                    if time.monotonic() >= deadline:
                        text = f"No new messages for `{self.agent_id}` after waiting {timeout_s}s."
                        if expected_from:
                            text = f"No message from `{expected_from}` after waiting {timeout_s}s."
                        if msgs:
                            text += f" {len(msgs)} unread message(s) from other agents: use bus_check_inbox."
                        return self._text(self._with_archive(text, archive))
                    time.sleep(1.5)

            if name == "bus_history":
                limit = max(1, min(100, _integer(args, "limit", 20)))
                topic = str(args.get("topic") or "").strip()
                number = _integer(args, "conversation_of", None)
                if number is not None:
                    found = self.client.conversation(self.agent_id, number)
                    title = f"Conversation #{found['conversation']}, {len(found['messages'])} message(s)"
                    title += ", archived: a reply makes it active again." if found["archived"] else "."
                    return self._text(f"{title}\n\n{self._format_messages(found['messages'], show_read=True)}")
                msgs = self.client.list_messages(agent_id=self.agent_id, limit=limit, topic=topic)
                if not msgs:
                    return self._text(f"No message history for `{self.agent_id}`.")
                return self._text(self._format_messages(msgs, show_read=True))

            return self._text(f"Unknown tool: {name}", is_error=True)
        except UnknownTopicError as exc:
            existing = f"Existing topics: {_topic_names(exc.topics)}." if exc.topics else "There is no topic yet."
            advice = {
                "bus_join_topic": "Join one of them, or set create=true.",
                "bus_send_message": "Use one of them, or create yours with bus_join_topic.",
            }.get(name, "")
            return self._text(f"{exc} {existing} {advice}".strip(), is_error=True)
        except AgentBusError as exc:
            return self._text(f"agent-bus error: {exc}", is_error=True)
        except BadArgumentError as exc:
            return self._text(str(exc), is_error=True)
        except Exception as exc:  # an error that stops this process takes the bus away from the whole session
            traceback.print_exc()
            return self._text(f"agent-bus error: {type(exc).__name__}: {exc}", is_error=True)

    def _tools(self) -> list[dict[str, Any]]:
        """Return the tools, with the argument in which this client must say who calls, if it needs one."""
        argument = client_facts(self.client_type).call_argument
        if not argument:
            return TOOLS
        asked = {
            "type": "string",
            "description": "Identifier of your conversation, given by agent-bus when it starts. Leave it out if you do not know it.",
        }
        tools = []
        for tool in TOOLS:
            schema = tool["inputSchema"]
            properties = {**schema["properties"], argument: asked}
            tools.append({**tool, "inputSchema": {**schema, "properties": properties}})
        return tools

    def _is_caller(self, agent: dict[str, Any]) -> bool:
        return bool(self.session_id) and agent.get("metadata", {}).get("session_id") == self.session_id

    def _not_identified(self) -> str:
        client = client_facts(self.client_type)
        reason = f"{client.label} did not say which conversation calls: the bus cannot act for this session."
        if client.call_argument:
            return (
                f"{reason} Its hook is missing: ask your user to run the installer of agent-bus again, then to restart "
                "this session."
            )
        return f"{reason} Ask your user to update {client.label} and agent-bus."

    def _read_messages(self, take: bool, limit: int) -> dict[str, Any]:
        """Take the messages of the caller, or only look at them."""
        read = self.client.take_messages if take else self.client.look_at_messages
        return read(
            self.agent_id,
            limit=limit,
            client_type=self.client_type,
            hostname=self.hostname,
            repo=self.repo,
            session_id=self.session_id,
        )

    @staticmethod
    def _with_archive(text: str, archive: str) -> str:
        return f"{archive}\n\n{text}" if archive else text

    @staticmethod
    def _format_messages(msgs: list[dict[str, Any]], show_read: bool = False) -> str:
        blocks = []
        for m in msgs:
            subj = f" | {m['subject']}" if m.get("subject") else ""
            reply = f" (reply to #{m['reply_to']})" if m.get("reply_to") else ""
            read_tag = " [Reminder]" if m.get("reminder") else ""
            if show_read:
                if m.get("expects_reply") and m.get("status"):
                    read_tag = _request_tag(m)
                else:
                    read_tag = " [read]" if m.get("read") else " [unread]"
                read_tag += " [archived]" if m.get("archived") else ""
            header = (
                f"### #{m['id']} from `{m['from_agent']}` -> `{m['to_agent']}`"
                f"{subj}{reply}{read_tag} ({_fmt_ts(m['created_at'])})"
            )
            blocks.append("\n".join([header, m["body"], *([] if show_read else hints(m))]))
        if not show_read and (hint := approval_hint(msgs)):
            blocks.append(hint)
        return "\n\n".join(blocks)

    @staticmethod
    def _ok(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    @staticmethod
    def _text(text: str, is_error: bool = False) -> dict[str, Any]:
        res: dict[str, Any] = {"content": [{"type": "text", "text": text}]}
        if is_error:
            res["isError"] = True
        return res

    def serve_stdio(self) -> None:
        start_signs(self.client_type, self.config_path)
        for raw_line in sys.stdin:
            line = raw_line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except json.JSONDecodeError:
                continue
            resp = self.handle_request(req)
            if resp is not None:
                sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
                sys.stdout.flush()


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the agent-bus stdio MCP server.")
    parser.add_argument(
        "--client",
        default=os.environ.get("AGENT_BUS_CLIENT", "agent"),
        help="Client type label (e.g. antigravity, claude)",
    )
    parser.add_argument("--config", default=None, help="Path to config.json")
    args = parser.parse_args()
    server = MCPBusServer(client_type=args.client, config_path=args.config)
    server.serve_stdio()


if __name__ == "__main__":
    main()
