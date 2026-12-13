"""Lightweight inbox watcher that exits as soon as a message arrives.

Designed to be run as a background task by Antigravity: while idle, it consumes
zero tokens; as soon as a message arrives on agent-bus, it prints the message
and exits 0, which automatically wakes up the Antigravity conversation.
"""

from __future__ import annotations

import argparse
import sys
import time
from typing import Any

from .client import AgentBusClient, AgentBusError
from .config import load_config, resolve_agent_id, short_hostname
from .format import approval_hint, message_lines, missed_line


def format_messages(agent_id: str, messages: list[dict[str, Any]]) -> str:
    lines = [f"[agent-bus] {len(messages)} message(s) received for `{agent_id}`:", ""]
    for m in messages:
        lines.extend(message_lines(m, tags=" [WAKE]" if m.get("wake") else ""))
    if hint := approval_hint(messages):
        lines.extend(["", hint])
    return "\n".join(lines)


def watch_once(
    client_type: str = "antigravity",
    agent_id: str | None = None,
    poll_interval: float = 2.0,
    timeout_seconds: float | None = None,
    config_path: str | None = None,
    client: AgentBusClient | None = None,
    missed: dict[str, int] | None = None,
) -> list[dict[str, Any]]:
    """Wait for messages and return them.

    `missed` receives the counts reported after a long absence. The server reports them only once, so
    the watcher then stops at once, even without a message.
    """
    cfg = load_config(config_path)
    resolved_id = agent_id or resolve_agent_id(client_type, cfg)
    hostname = short_hostname()
    bus = client or AgentBusClient(config_path=config_path)
    deadline = (time.monotonic() + timeout_seconds) if timeout_seconds else None

    while True:
        try:
            inbox = bus.fetch_inbox_full(
                agent_id=resolved_id,
                mark_read=True,
                limit=20,
                client_type=client_type,
                hostname=hostname,
                touch=True,
                watching=True,
                include_missed=missed is not None,
            )
            messages: list[dict[str, Any]] = inbox.get("messages", [])
            if missed is not None:
                missed.update(inbox.get("missed", {}))
            if messages or missed:
                return messages
        except AgentBusError as exc:
            sys.stderr.write(f"[agent-bus-watch] transient error: {exc}\n")

        if deadline is not None and time.monotonic() >= deadline:
            return []
        time.sleep(max(0.2, poll_interval))


def main() -> None:
    parser = argparse.ArgumentParser(description="Wait for an incoming agent-bus message, print it, and exit.")
    parser.add_argument(
        "--client",
        default=None,
        help="Client type (inferred from --agent-id prefix before '@' if omitted, else antigravity)",
    )
    parser.add_argument("--agent-id", default=None, help="Explicit agent_id to watch")
    parser.add_argument(
        "--interval",
        type=float,
        default=2.0,
        help="Polling interval in seconds (default: 2.0)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=0.0,
        help="Optional timeout in seconds (0 = wait indefinitely)",
    )
    parser.add_argument("--config", default=None, help="Path to config.json")
    args = parser.parse_args()

    inferred_client = args.client
    if not inferred_client:
        inferred_client = args.agent_id.split("@", 1)[0] if args.agent_id and "@" in args.agent_id else "antigravity"

    if inferred_client in ("codex", "copilot-cli"):
        # These clients are not woken when a background command ends: the watcher would mark messages
        # as read without anyone seeing them, and make agent-bus-wake back off.
        label = "Codex" if inferred_client == "codex" else "Copilot CLI"
        sys.stderr.write(
            f"[agent-bus-watch] not useful with {label}: hooks deliver messages during turns, "
            "and agent-bus-wake wakes the session (wake=true). Do not retry.\n"
        )
        sys.exit(2)

    if inferred_client in ("copilot-vscode", "opencode"):
        label = "Copilot (VS Code)" if inferred_client == "copilot-vscode" else "OpenCode"
        sys.stderr.write(
            f"[agent-bus-watch] not useful with {label}: hooks deliver messages during turns, "
            "and a background command does not wake the session. Do not retry.\n"
        )
        sys.exit(2)

    cfg = load_config(args.config)
    resolved_id = args.agent_id or resolve_agent_id(inferred_client, cfg)
    missed: dict[str, int] = {}
    msgs = watch_once(
        client_type=inferred_client,
        agent_id=resolved_id,
        poll_interval=args.interval,
        timeout_seconds=args.timeout if args.timeout > 0 else None,
        config_path=args.config,
        missed=missed,
    )
    if missed:
        print(missed_line(missed))
    if msgs:
        print(format_messages(resolved_id, msgs))
    elif not missed:
        print(f"[agent-bus-watch] no message for `{resolved_id}` before the timeout.")


if __name__ == "__main__":
    main()
