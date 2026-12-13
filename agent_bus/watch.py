"""Lightweight inbox watcher that exits as soon as a message arrives.

Designed to be run as a background task by Antigravity: while idle, it consumes
zero tokens; as soon as a message arrives on agent-bus, it prints the message
and exits 0, which automatically wakes up the Antigravity conversation.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import os
import signal
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .client import AgentBusClient, AgentBusError
from .config import _proc_arguments, load_config, resolve_agent_id, short_hostname
from .format import approval_hint, message_lines, missed_line


def _watcher_pid_file(agent_id: str, config_dir: str | Path) -> Path:
    digest = hashlib.sha256(agent_id.encode("utf-8")).hexdigest()[:12]
    return Path(config_dir) / f"watch_{digest}.pid"


def _is_agent_bus_watch_process(pid: int) -> bool:
    """Return True only when `pid` is a live `agent-bus-watch` process (guards against PID reuse)."""
    args = [arg for arg in _proc_arguments(pid) if arg]
    if not args:
        return False
    return any(os.path.basename(arg) == "agent-bus-watch" or arg == "agent_bus.watch" for arg in args)


def _terminate_previous_watcher(pid_file: Path, wait_seconds: float = 1.0) -> int | None:
    """Terminate an older `agent-bus-watch` recorded in `pid_file`, if it is still running."""
    try:
        raw = pid_file.read_text(encoding="utf-8").strip()
        old_pid = int(raw)
    except (OSError, ValueError):
        return None
    if old_pid <= 0 or old_pid == os.getpid():
        return None
    if not _is_agent_bus_watch_process(old_pid):
        return None
    try:
        os.kill(old_pid, signal.SIGTERM)
    except OSError:
        return None
    deadline = time.monotonic() + max(0.0, wait_seconds)
    while time.monotonic() < deadline:
        if not _is_agent_bus_watch_process(old_pid):
            break
        time.sleep(0.05)
    return old_pid


@contextmanager
def _claim_watcher_slot(agent_id: str, config_dir: str | Path) -> Iterator[Path]:
    """Ensure at most one `agent-bus-watch` runs per `agent_id` by replacing any stale watcher."""
    pid_file = _watcher_pid_file(agent_id, config_dir)
    lock_file = pid_file.with_suffix(".lock")
    my_pid = str(os.getpid())
    claimed = False
    try:
        pid_file.parent.mkdir(parents=True, exist_ok=True)
        with lock_file.open("a+", encoding="utf-8") as lock_fh:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
            try:
                _terminate_previous_watcher(pid_file)
                tmp_file = pid_file.with_name(f".{pid_file.name}.{my_pid}.tmp")
                tmp_file.write_text(f"{my_pid}\n", encoding="utf-8")
                os.replace(tmp_file, pid_file)
                claimed = True
            finally:
                fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass

    try:
        yield pid_file
    finally:
        if claimed:
            try:
                with lock_file.open("a+", encoding="utf-8") as lock_fh:
                    fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
                    try:
                        if pid_file.is_file() and pid_file.read_text(encoding="utf-8").strip() == my_pid:
                            pid_file.unlink(missing_ok=True)
                    finally:
                        fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass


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
    with _claim_watcher_slot(resolved_id, cfg["config_dir"]):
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
