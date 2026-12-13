"""Automatic inbox-injection hook for Antigravity, Claude Code and Codex.

Reads the hook payload from stdin, polls the central agent-bus server with a short
timeout (never blocking the agent if offline), and formats unread messages into the
exact hook response schema expected by the host agent.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any

from .client import AgentBusClient, AgentBusError
from .config import folder_name, load_config, resolve_agent_id, short_hostname
from .format import approval_hint, format_time, message_lines, missed_line
from .wake_daemon import queued_message_ids


def format_injected_notice(
    agent_id: str,
    messages: list[dict[str, Any]],
    wake_notes: list[dict[str, Any]] | None = None,
    missed: dict[str, int] | None = None,
) -> str:
    lines: list[str] = []
    if missed:
        lines.append(missed_line(missed))
        if messages or wake_notes:
            lines.append("")
    if wake_notes:
        lines.append(f"[agent-bus] Background activity for `{agent_id}` while you were away:")
        for n in wake_notes:
            lines.append(f"- [{format_time(n['created_at'])}] {n['summary']}")
        if messages:
            lines.append("")
    if messages:
        lines.append(f"[agent-bus] {len(messages)} new message(s) for `{agent_id}`:")
        lines.append("")
        for m in messages:
            lines.extend(message_lines(m))
        lines.append("")
        lines.append("Use `bus_send_message` to reply if needed.")
        if hint := approval_hint(messages):
            lines.append(hint)
    return "\n".join(lines)


def detect_client_type(payload: dict[str, Any], explicit: str | None) -> str:
    if explicit:
        return explicit
    if "conversationId" in payload or "hookEventName" in payload:
        return "antigravity"
    if "session_id" in payload or "hook_event_name" in payload:
        return "claude"
    return "agent"


def run_hook(
    payload: dict[str, Any],
    client_type: str | None = None,
    config_path: str | None = None,
    client: AgentBusClient | None = None,
    scope_key: str | None = None,
) -> dict[str, Any]:
    resolved_client = detect_client_type(payload, client_type)
    cfg = load_config(config_path)

    cwd = str(payload.get("cwd") or "")
    repo = folder_name(cwd) if cwd else ""
    hostname = short_hostname()
    session_id = str(
        payload.get("session_id") or payload.get("sessionId") or payload.get("conversationId") or ""
    ).strip()
    agent_id = resolve_agent_id(
        resolved_client,
        cfg,
        cwd=cwd or None,
        session_id=session_id,
        scope_key=scope_key,
    )

    event_name = str(payload.get("hook_event_name") or payload.get("hookEventName") or "")

    bus = client or AgentBusClient(
        config_path=config_path,
        timeout=min(float(cfg.get("timeout", 3.0)), 1.5),
    )

    # Stop / agentStop hook: mark the session as idle (do not inject messages into a stopped turn).
    # Copilot CLI userPromptSubmitted: config-file hook output is dropped by Copilot CLI, so only
    # mark the session as busy without reading or marking messages read; sessionStart and postToolUse
    # deliver messages via additionalContext.
    if event_name in ("Stop", "agentStop") or (
        resolved_client == "copilot-cli" and event_name == "userPromptSubmitted"
    ):
        try:
            meta: dict[str, Any] = {}
            if session_id:
                meta["session_id"] = session_id
            if cwd:
                meta["cwd"] = cwd
            bus.set_status(
                agent_id=agent_id,
                status="idle" if event_name in ("Stop", "agentStop") else "busy",
                client_type=resolved_client,
                hostname=hostname,
                repo=repo,
                metadata=meta,
            )
        except AgentBusError:
            pass
        return {}

    status = (
        "busy"
        if event_name in ("UserPromptSubmit", "PostToolUse", "PreInvocation", "sessionStart", "postToolUse")
        else ""
    )
    in_wake = os.environ.get("AGENT_BUS_IN_WAKE") == "1"
    try:
        if resolved_client == "codex" and event_name == "UserPromptSubmit":
            queued = queued_message_ids(agent_id, str(payload.get("prompt") or ""))
            if queued:
                bus.ack_messages(agent_id, queued)
        inbox = bus.fetch_inbox_full(
            agent_id=agent_id,
            mark_read=True,
            limit=20,
            client_type=resolved_client,
            hostname=hostname,
            repo=repo,
            session_id=session_id,
            cwd=cwd,
            status=status,
            include_wake_notes=not in_wake,
            include_missed=True,
        )
    except AgentBusError:
        return {}

    messages, wake_notes, missed = inbox.get("messages", []), inbox.get("wake_notes", []), inbox.get("missed")
    if not messages and not wake_notes and not missed:
        return {}

    notice = format_injected_notice(agent_id, messages, wake_notes=wake_notes, missed=missed)

    if resolved_client == "antigravity":
        return {
            "injectSteps": [
                {
                    "systemMessage": {
                        "systemMessage": notice,
                    }
                }
            ]
        }

    if resolved_client == "copilot-cli" and event_name in ("sessionStart", "postToolUse", ""):
        return {"additionalContext": notice}

    # Claude Code / Codex hook output format (UserPromptSubmit / PostToolUse)
    event_name = payload.get("hook_event_name") or "PostToolUse"
    return {
        "hookSpecificOutput": {
            "hookEventName": event_name,
            "additionalContext": notice,
        }
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="agent-bus inbox hook for Antigravity / Claude Code / Codex / Copilot CLI."
    )
    parser.add_argument(
        "--client",
        choices=["antigravity", "claude", "codex", "copilot-cli"],
        default=None,
        help="Explicit host agent type (auto-detected from stdin if omitted).",
    )
    parser.add_argument(
        "--event",
        default=None,
        help="Explicit hook event name (useful when the host does not include hook_event_name in stdin).",
    )
    parser.add_argument("--config", default=None, help="Path to config.json")
    args = parser.parse_args()

    raw = sys.stdin.read().strip()
    try:
        payload = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        payload = {}
    if not isinstance(payload, dict):
        payload = {}
    if args.event and not payload.get("hook_event_name") and not payload.get("hookEventName"):
        payload["hookEventName"] = args.event

    result = run_hook(payload, client_type=args.client, config_path=args.config)
    sys.stdout.write(json.dumps(result, ensure_ascii=False) + "\n")
    sys.stdout.flush()


if __name__ == "__main__":
    main()
