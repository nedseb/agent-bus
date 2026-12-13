"""Stdio MCP server (JSON-RPC 2.0) bridging Antigravity, Claude Code and Codex to agent-bus."""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .client import AgentBusClient, AgentBusError
from .config import (
    detect_ancestor_scope,
    folder_name,
    load_config,
    resolve_agent_id,
    save_agent_id,
    short_hostname,
)
from .version import get_version

PROTOCOL_VERSION = "2024-11-05"

TOOLS: list[dict[str, Any]] = [
    {
        "name": "bus_register",
        "description": (
            "Register or update your identity on the shared multi-machine agent-bus "
            "(Antigravity, Claude Code and Codex). Persists your chosen name locally so "
            "automatic inbox hooks use the same identity."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "Readable agent name (e.g. 'antigravity@desktop:docs' or 'claude@laptop:api'). Optional; defaults to <client>@<hostname>.",
                },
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
            "List all agents (Antigravity, Claude Code and Codex across all machines) "
            "registered on the shared agent-bus, with their online status, host, repo, and task."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "online_only": {
                    "type": "boolean",
                    "description": "If true, only show agents seen in the last 15 minutes.",
                }
            },
        },
    },
    {
        "name": "bus_send_message",
        "description": (
            "Send a message to another agent (Antigravity, Claude Code or Codex on any machine) "
            "or broadcast to everyone with to='all'."
        ),
        "inputSchema": {
            "type": "object",
            "required": ["to", "body"],
            "properties": {
                "to": {
                    "type": "string",
                    "description": "Recipient agent_id (from bus_list_agents) or 'all' to broadcast.",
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
                    "description": "Optional message ID this message replies to.",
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
        "description": "View recent message history involving this agent (sent, received, and broadcasts).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "description": "Number of recent messages to return (default: 20).",
                }
            },
        },
    },
]


def _fmt_ts(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=UTC).astimezone().strftime("%Y-%m-%d %H:%M:%S")


def _detect_repo() -> str:
    try:
        return folder_name(Path.cwd())
    except OSError:
        return ""


class MCPBusServer:
    """JSON-RPC 2.0 stdio MCP server for agent-bus."""

    def __init__(
        self,
        client_type: str = "agent",
        config_path: str | None = None,
        client: AgentBusClient | None = None,
        scope_key: str | None = None,
    ) -> None:
        self.client_type = client_type
        self.cfg = load_config(config_path)
        self.client = client or AgentBusClient(config_path=config_path)
        self.hostname = short_hostname()
        self.scope_key = scope_key if scope_key is not None else detect_ancestor_scope(client_type)
        try:
            self.cwd = str(Path.cwd())
        except OSError:
            self.cwd = ""
        self.repo = _detect_repo()
        self.agent_id = resolve_agent_id(client_type, self.cfg, cwd=self.cwd or None, scope_key=self.scope_key)

    def _refresh_agent_id(self) -> str:
        """Pick up any session-scoped agent_id written by hooks in this process scope."""
        self.agent_id = resolve_agent_id(self.client_type, self.cfg, cwd=self.cwd or None, scope_key=self.scope_key)
        return self.agent_id

    def handle_request(self, req: dict[str, Any]) -> dict[str, Any] | None:
        method = req.get("method")
        req_id = req.get("id")
        params = req.get("params") or {}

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
            return self._ok(req_id, {"tools": TOOLS})

        if method == "tools/call":
            name = params.get("name", "")
            args = params.get("arguments") or {}
            return self._ok(req_id, self._call_tool(name, args))

        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }

    def _call_tool(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        try:
            self._refresh_agent_id()
            if name == "bus_register":
                chosen = str(args.get("name") or "").strip() or self.agent_id
                self.agent_id = chosen
                save_agent_id(
                    chosen,
                    self.client_type,
                    self.cfg.get("config_dir"),
                    cwd=self.cwd or None,
                    scope_key=self.scope_key,
                )
                repo = str(args.get("repo") or self.repo)
                task = str(args.get("task") or "")
                status = str(args.get("status") or "active")
                agent = self.client.register_agent(
                    agent_id=chosen,
                    client_type=self.client_type,
                    hostname=self.hostname,
                    repo=repo,
                    task=task,
                    status=status,
                )
                return self._text(
                    f"Registered as `{agent['agent_id']}` (host={agent['hostname']}, repo={agent['repo']}, status={agent['status']})."
                )

            if name == "bus_list_agents":
                online_only = bool(args.get("online_only", False))
                agents = self.client.list_agents(online_only=online_only)
                if not agents:
                    return self._text(f"No agents registered yet. Your current ID is `{self.agent_id}`.")
                lines = [f"Your ID: `{self.agent_id}`", ""]
                for a in agents:
                    state = "online" if a.get("online") else "offline"
                    watch_part = ", watching" if a.get("watching") else ""
                    status_part = f", {a['status']}" if a.get("status") else ""
                    task_part = f" — {a['task']}" if a.get("task") else ""
                    repo_part = f" [{a['repo']}]" if a.get("repo") else ""
                    lines.append(
                        f"- `{a['agent_id']}` ({a['client_type']}@{a['hostname']}, {state}{status_part}{watch_part}){repo_part}{task_part} (last seen {_fmt_ts(a['last_seen'])})"
                    )
                return self._text("\n".join(lines))

            if name == "bus_send_message":
                to = str(args.get("to") or "").strip()
                body = str(args.get("body") or "").strip()
                if not to or not body:
                    return self._text("Both `to` and `body` are required.", is_error=True)
                subject = str(args.get("subject") or "").strip()
                reply_to = args.get("reply_to")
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
                )
                wake_note = " (wake=true)" if wake else ""
                warn_note = f"\nWarning: {msg['warning']}" if msg.get("warning") else ""
                return self._text(
                    f"Message #{msg['id']} sent from `{msg['from_agent']}` to `{msg['to_agent']}`{wake_note}.{warn_note}"
                )

            if name == "bus_check_inbox":
                mark_read = bool(args.get("mark_read", True))
                limit = int(args.get("limit", 50))
                msgs = self.client.fetch_inbox(
                    agent_id=self.agent_id,
                    mark_read=mark_read,
                    limit=limit,
                    client_type=self.client_type,
                    hostname=self.hostname,
                    repo=self.repo,
                )
                if not msgs:
                    return self._text(f"No unread messages for `{self.agent_id}`.")
                return self._text(self._format_messages(msgs))

            if name == "bus_wait_for_message":
                timeout_s = max(1, min(120, int(args.get("timeout_seconds", 30))))
                expected_from = str(args.get("from_agent") or "").strip()
                deadline = time.monotonic() + timeout_s
                while True:
                    msgs = self.client.fetch_inbox(
                        agent_id=self.agent_id,
                        mark_read=True,
                        limit=50,
                        client_type=self.client_type,
                        hostname=self.hostname,
                        repo=self.repo,
                    )
                    if expected_from:
                        matching = [m for m in msgs if m["from_agent"] == expected_from]
                        if matching:
                            return self._text(self._format_messages(msgs))
                    elif msgs:
                        return self._text(self._format_messages(msgs))
                    if time.monotonic() >= deadline:
                        return self._text(f"No new messages for `{self.agent_id}` after waiting {timeout_s}s.")
                    time.sleep(1.5)

            if name == "bus_history":
                limit = max(1, min(100, int(args.get("limit", 20))))
                msgs = self.client.list_messages(agent_id=self.agent_id, limit=limit)
                if not msgs:
                    return self._text(f"No message history for `{self.agent_id}`.")
                return self._text(self._format_messages(msgs, show_read=True))

            return self._text(f"Unknown tool: {name}", is_error=True)
        except AgentBusError as exc:
            return self._text(f"agent-bus error: {exc}", is_error=True)

    @staticmethod
    def _format_messages(msgs: list[dict[str, Any]], show_read: bool = False) -> str:
        blocks = []
        for m in msgs:
            subj = f" | {m['subject']}" if m.get("subject") else ""
            reply = f" (reply to #{m['reply_to']})" if m.get("reply_to") else ""
            read_tag = ""
            if show_read:
                read_tag = " [read]" if m.get("read") else " [unread]"
            header = (
                f"### #{m['id']} from `{m['from_agent']}` -> `{m['to_agent']}`"
                f"{subj}{reply}{read_tag} ({_fmt_ts(m['created_at'])})"
            )
            blocks.append(f"{header}\n{m['body']}")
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
