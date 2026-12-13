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
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .client import AgentBusClient, AgentBusError
from .config import load_config, resolve_agent_id, short_hostname
from .wake_daemon import queued_message_ids


def _fmt_ts(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=UTC).astimezone().strftime("%H:%M:%S")


def format_injected_notice(
    agent_id: str,
    messages: list[dict[str, Any]],
    wake_notes: list[dict[str, Any]] | None = None,
) -> str:
    lines: list[str] = []
    if wake_notes:
        lines.append(f"[agent-bus] Background activity for `{agent_id}` while you were away:")
        for n in wake_notes:
            lines.append(f"- [{_fmt_ts(n['created_at'])}] {n['summary']}")
        if messages:
            lines.append("")
    if messages:
        lines.append(f"[agent-bus] {len(messages)} new message(s) for `{agent_id}`:")
        lines.append("")
        for m in messages:
            subj = f" — {m['subject']}" if m.get("subject") else ""
            target = " (broadcast)" if m.get("to_agent") == "all" else ""
            lines.append(f"- #{m['id']} from `{m['from_agent']}`{target}{subj} [{_fmt_ts(m['created_at'])}]:")
            for body_line in str(m.get("body", "")).splitlines():
                lines.append(f"  {body_line}")
        lines.append("")
        lines.append("Use `bus_send_message` to reply if needed.")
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
    repo = Path(cwd).name if cwd else ""
    hostname = short_hostname()
    session_id = str(payload.get("session_id") or payload.get("conversationId") or "").strip()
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

    # Stop hook: simply mark the session as idle (do not inject messages into a stopped turn)
    if event_name == "Stop":
        try:
            meta: dict[str, Any] = {}
            if session_id:
                meta["session_id"] = session_id
            if cwd:
                meta["cwd"] = cwd
            bus.set_status(
                agent_id=agent_id,
                status="idle",
                client_type=resolved_client,
                hostname=hostname,
                repo=repo,
                metadata=meta,
            )
        except AgentBusError:
            pass
        return {}

    status = "busy" if event_name in ("UserPromptSubmit", "PostToolUse", "PreInvocation") else ""
    in_wake = os.environ.get("AGENT_BUS_IN_WAKE") == "1"
    try:
        if resolved_client == "codex" and event_name == "UserPromptSubmit":
            queued = queued_message_ids(agent_id, str(payload.get("prompt") or ""))
            if queued:
                bus.ack_messages(agent_id, queued)
        messages, wake_notes = bus.fetch_inbox_with_notes(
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
        )
    except AgentBusError:
        return {}

    if not messages and not wake_notes:
        return {}

    notice = format_injected_notice(agent_id, messages, wake_notes=wake_notes)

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

    # Claude Code hook output format (UserPromptSubmit / PostToolUse)
    event_name = payload.get("hook_event_name") or "PostToolUse"
    return {
        "hookSpecificOutput": {
            "hookEventName": event_name,
            "additionalContext": notice,
        }
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="agent-bus inbox hook for Antigravity / Claude Code / Codex.")
    parser.add_argument(
        "--client",
        choices=["antigravity", "claude", "codex"],
        default=None,
        help="Explicit host agent type (auto-detected from stdin if omitted).",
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

    result = run_hook(payload, client_type=args.client, config_path=args.config)
    sys.stdout.write(json.dumps(result, ensure_ascii=False) + "\n")
    sys.stdout.flush()


if __name__ == "__main__":
    main()
