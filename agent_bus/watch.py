"""Lightweight inbox watcher that exits as soon as a message arrives.

Designed to be run as a background task by Antigravity: while idle, it consumes
zero tokens; as soon as a message arrives on agent-bus, it prints the message
and exits 0, which automatically wakes up the Antigravity conversation.
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import UTC, datetime
from typing import Any

from .client import AgentBusClient, AgentBusError
from .config import load_config, resolve_agent_id, short_hostname


def _fmt_ts(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=UTC).astimezone().strftime("%H:%M:%S")


def format_messages(agent_id: str, messages: list[dict[str, Any]]) -> str:
    lines = [f"[agent-bus] {len(messages)} message(s) received for `{agent_id}`:", ""]
    for m in messages:
        subj = f" — {m['subject']}" if m.get("subject") else ""
        wake_tag = " [WAKE]" if m.get("wake") else ""
        target = " (broadcast)" if m.get("to_agent") == "all" else ""
        lines.append(f"- #{m['id']} from `{m['from_agent']}`{target}{subj}{wake_tag} [{_fmt_ts(m['created_at'])}]:")
        for body_line in str(m.get("body", "")).splitlines():
            lines.append(f"  {body_line}")
    return "\n".join(lines)


def watch_once(
    client_type: str = "antigravity",
    agent_id: str | None = None,
    poll_interval: float = 2.0,
    timeout_seconds: float | None = None,
    config_path: str | None = None,
    client: AgentBusClient | None = None,
) -> list[dict[str, Any]]:
    cfg = load_config(config_path)
    resolved_id = agent_id or resolve_agent_id(client_type, cfg)
    hostname = short_hostname()
    bus = client or AgentBusClient(config_path=config_path)
    deadline = (time.monotonic() + timeout_seconds) if timeout_seconds else None

    while True:
        try:
            msgs = bus.fetch_inbox(
                agent_id=resolved_id,
                mark_read=True,
                limit=20,
                client_type=client_type,
                hostname=hostname,
                touch=True,
                watching=True,
            )
            if msgs:
                return msgs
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

    if inferred_client == "codex":
        # Codex is not woken when a background command ends: the watcher would mark messages
        # as read without anyone seeing them, and make agent-bus-wake back off.
        sys.stderr.write(
            "[agent-bus-watch] not useful with Codex: hooks deliver messages during turns, "
            "and agent-bus-wake wakes the session (wake=true). Do not retry.\n"
        )
        sys.exit(2)

    cfg = load_config(args.config)
    resolved_id = args.agent_id or resolve_agent_id(inferred_client, cfg)
    msgs = watch_once(
        client_type=inferred_client,
        agent_id=resolved_id,
        poll_interval=args.interval,
        timeout_seconds=args.timeout if args.timeout > 0 else None,
        config_path=args.config,
    )
    if msgs:
        print(format_messages(resolved_id, msgs))
    else:
        print(f"[agent-bus-watch] no message for `{resolved_id}` before the timeout.")


if __name__ == "__main__":
    main()
