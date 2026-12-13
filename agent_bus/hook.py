"""Automatic inbox-injection hook for Antigravity, Claude Code and Codex.

Reads the hook payload from stdin, polls the central agent-bus server with a short
timeout (never blocking the agent if offline), and formats unread messages into the
exact hook response schema expected by the host agent.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import sys
import time
from collections.abc import Callable
from typing import Any

from .client import AgentBusClient, AgentBusError, NameTakenError
from .config import folder_name, load_config, resolve_copilot_client, short_hostname
from .format import approval_hint, format_time, message_lines, missed_line
from .identity import forget_name, has_chosen_name, hook_session, names_of_session, resolve_agent_id
from .titles import read_title
from .user_waits import seconds_since_user_wrote
from .wake_daemon import queued_message_ids

# Copilot CLI caps total additionalContext across all postToolUse hooks at 10 KiB.
# Keep a 2 KiB margin for other hooks.
COPILOT_MAX_CONTEXT_BYTES = 8192
TRUNCATED_HINT = "\n[truncated — use `bus_history` to read the full message]"


def _utf8_len(text: str) -> int:
    return len(text.encode("utf-8"))


def _truncate_utf8(text: str, max_bytes: int) -> str:
    if max_bytes <= 0:
        return ""
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text
    return encoded[:max_bytes].decode("utf-8", errors="ignore")


def _fit_messages_for_budget(
    agent_id: str,
    messages: list[dict[str, Any]],
    wake_notes: list[dict[str, Any]] | None,
    missed: dict[str, int] | None,
    max_bytes: int,
) -> tuple[list[dict[str, Any]], str]:
    """Select whole messages that fit within `max_bytes` UTF-8; truncate only if the first alone exceeds it."""
    if not messages:
        notice = format_injected_notice(agent_id, [], wake_notes=wake_notes, missed=missed)
        return [], _truncate_utf8(notice, max_bytes)

    selected: list[dict[str, Any]] = []
    last_notice = ""
    for msg in messages:
        candidate = [*selected, msg]
        notice = format_injected_notice(agent_id, candidate, wake_notes=wake_notes, missed=missed)
        if _utf8_len(notice) <= max_bytes:
            selected = candidate
            last_notice = notice
            continue
        if selected:
            break
        # Single message exceeds budget on its own: truncate its body so it fits and is not stuck forever.
        trimmed = dict(msg)
        overhead = _utf8_len(
            format_injected_notice(
                agent_id,
                [{**msg, "body": TRUNCATED_HINT}],
                wake_notes=wake_notes,
                missed=missed,
            )
        )
        body_budget = max(0, max_bytes - overhead)
        trimmed["body"] = _truncate_utf8(str(msg.get("body", "")), body_budget) + TRUNCATED_HINT
        selected = [trimmed]
        last_notice = format_injected_notice(agent_id, selected, wake_notes=wake_notes, missed=missed)
        if _utf8_len(last_notice) > max_bytes:
            last_notice = _truncate_utf8(last_notice, max_bytes)
        break
    return selected, last_notice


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
        return resolve_copilot_client(explicit)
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
    session_id, from_subagent = hook_session(resolved_client, payload)

    def current_name() -> str:
        return resolve_agent_id(
            resolved_client,
            cfg,
            cwd=cwd or None,
            session_id=session_id,
            scope_key=scope_key,
        )

    agent_id = current_name()

    bus = client or AgentBusClient(
        config_path=config_path,
        timeout=min(float(cfg.get("timeout", 3.0)), 1.5),
    )

    name_notes: list[dict[str, Any]] = []

    def contact(method: Callable[..., dict[str, Any]], **arguments: Any) -> dict[str, Any]:
        """Contact the bus under the name of this session, or its automatic one if another session took it."""
        nonlocal agent_id
        if not has_chosen_name(resolved_client, cfg, session_id):
            return method(agent_id=agent_id, **arguments)
        try:
            return method(agent_id=agent_id, chosen=True, **arguments)
        except NameTakenError as exc:
            forget_name(resolved_client, cfg, session_id)
            agent_id = current_name()
            name_notes.append({"created_at": time.time(), "summary": f"{exc} This session is now `{agent_id}`."})
            return method(agent_id=agent_id, **arguments)

    if from_subagent:
        # Only a contact: the main conversation receives the messages, and says when its turn ends
        with contextlib.suppress(AgentBusError):
            contact(
                bus.fetch_inbox_full,
                mark_read=False,
                limit=1,
                client_type=resolved_client,
                hostname=hostname,
                repo=repo,
                session_id=session_id,
                cwd=cwd,
            )
        return {}

    event_name = str(payload.get("hook_event_name") or payload.get("hookEventName") or "")
    # None when there is no title to tell: the bus keeps the one it knows. An empty one makes it forget.
    title = (read_title(resolved_client, session_id, payload) or None) if cfg["share_titles"] else ""
    user_wrote = seconds_since_user_wrote(resolved_client, event_name, payload)

    # Stop / agentStop hook: mark the session as idle (do not inject messages into a stopped turn).
    # Copilot CLI userPromptSubmitted: config-file hook output is dropped by Copilot CLI, so only
    # mark the session as busy without reading or marking messages read; sessionStart and postToolUse
    # deliver messages via additionalContext.
    if event_name in ("Stop", "agentStop") or (
        resolved_client in ("copilot-cli", "copilot-vscode") and event_name == "userPromptSubmitted"
    ):
        try:
            meta: dict[str, Any] = {}
            if session_id:
                meta["session_id"] = session_id
            if cwd:
                meta["cwd"] = cwd
            contact(
                bus.set_status,
                status="idle" if event_name in ("Stop", "agentStop") else "busy",
                client_type=resolved_client,
                hostname=hostname,
                repo=repo,
                metadata=meta,
                title=title,
                user_wrote=user_wrote,
            )
        except AgentBusError:
            pass
        return {}

    status = "busy" if event_name in ("UserPromptSubmit", "PostToolUse", "PreInvocation", "postToolUse") else ""
    in_wake = os.environ.get("AGENT_BUS_IN_WAKE") == "1"
    is_copilot_budgeted = resolved_client in ("copilot-cli", "copilot-vscode") and event_name in (
        "sessionStart",
        "postToolUse",
        "",
    )
    try:
        queued: list[int] = []
        if resolved_client == "codex" and event_name == "UserPromptSubmit":
            names = names_of_session(resolved_client, session_id, agent_id)
            queued = queued_message_ids(names, str(payload.get("prompt") or ""))
        inbox = contact(
            bus.fetch_inbox_full,
            mark_read=not is_copilot_budgeted,
            limit=20,
            client_type=resolved_client,
            hostname=hostname,
            repo=repo,
            session_id=session_id,
            cwd=cwd,
            status=status,
            include_wake_notes=not in_wake,
            include_missed=True,
            consume_meta=True if is_copilot_budgeted else None,
            title=title,
            user_wrote=user_wrote,
        )
        if queued:
            # After the contact: the bus then knows that this name is one of the session. The other messages
            # are already marked as read, so a failure here must not hide them
            with contextlib.suppress(AgentBusError):
                bus.ack_messages(agent_id, queued)
            inbox["messages"] = [m for m in inbox.get("messages", []) if m["id"] not in queued]
    except AgentBusError:
        return {}

    messages, missed = inbox.get("messages", []), inbox.get("missed")
    wake_notes = [*name_notes, *inbox.get("wake_notes", [])]
    if not messages and not wake_notes and not missed:
        return {}

    if is_copilot_budgeted:
        delivered, notice = _fit_messages_for_budget(
            agent_id,
            messages,
            wake_notes=wake_notes,
            missed=missed,
            max_bytes=COPILOT_MAX_CONTEXT_BYTES,
        )
        if delivered:
            with contextlib.suppress(AgentBusError):
                bus.ack_messages(agent_id, [int(m["id"]) for m in delivered])
        return {"additionalContext": notice}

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
        description="agent-bus inbox hook for Antigravity / Claude Code / Codex / Copilot / OpenCode."
    )
    parser.add_argument(
        "--client",
        choices=["antigravity", "claude", "codex", "copilot-cli", "copilot-vscode", "opencode"],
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
