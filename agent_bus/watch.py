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
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .client import AgentBusClient, AgentBusError
from .clients import CLIENTS
from .config import _proc_arguments, detect_ancestor_scope, has_ended, load_config, short_hostname
from .format import approval_hint, message_lines, missed_line
from .identity import identify_caller, resolve_agent_id, window_conversation


def _watcher_pid_file(agent_id: str, config_dir: str | Path) -> Path:
    digest = hashlib.sha256(agent_id.encode("utf-8")).hexdigest()[:12]
    return Path(config_dir) / f"watch_{digest}.pid"


def _cmdline_agent_id(args: list[str]) -> str | None:
    """Extract `--agent-id` from a process command line when explicitly passed."""
    for idx, arg in enumerate(args):
        if arg == "--agent-id" and idx + 1 < len(args):
            return args[idx + 1]
        if arg.startswith("--agent-id="):
            return arg.split("=", 1)[1]
    return None


def _is_agent_bus_watch_process(pid: int, agent_id: str | None = None) -> bool:
    """Return True only when `pid` is a live `agent-bus-watch` for `agent_id` (guards PID reuse)."""
    args = [arg for arg in _proc_arguments(pid) if arg]
    if not args:
        return False
    if not any(os.path.basename(arg) == "agent-bus-watch" or arg == "agent_bus.watch" for arg in args):
        return False
    if agent_id is not None:
        cmd_agent_id = _cmdline_agent_id(args)
        if cmd_agent_id is not None and cmd_agent_id != agent_id:
            return False
    return True


def _read_pid(pid_file: Path) -> int | None:
    try:
        pid = int(pid_file.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None
    return pid if pid > 0 else None


def _terminate_watcher_pid(old_pid: int | None, agent_id: str, wait_seconds: float = 2.0) -> int | None:
    """Terminate an older `agent-bus-watch` with `old_pid`, if it is still running."""
    if old_pid is None or old_pid == os.getpid():
        return None
    if not _is_agent_bus_watch_process(old_pid, agent_id=agent_id):
        return None
    try:
        os.kill(old_pid, signal.SIGTERM)
    except OSError:
        return None
    deadline = time.monotonic() + max(0.0, wait_seconds)
    while time.monotonic() < deadline:
        if not _is_agent_bus_watch_process(old_pid, agent_id=agent_id):
            break
        time.sleep(0.05)
    return old_pid


def _has_live_successor(pid_file: Path, agent_id: str) -> bool:
    """Return True when another live `agent-bus-watch` for `agent_id` now owns `pid_file`."""
    other_pid = _read_pid(pid_file)
    return other_pid is not None and other_pid != os.getpid() and _is_agent_bus_watch_process(other_pid, agent_id)


@contextmanager
def _claim_watcher_slot(agent_id: str, config_dir: str | Path) -> Iterator[Path]:
    """Ensure at most one `agent-bus-watch` runs per `agent_id` by replacing any stale watcher."""
    pid_file = _watcher_pid_file(agent_id, config_dir)
    lock_file = pid_file.with_suffix(".lock")
    my_pid = str(os.getpid())
    claimed = False
    old_pid: int | None = None
    try:
        pid_file.parent.mkdir(parents=True, exist_ok=True)
        with lock_file.open("a+", encoding="utf-8") as lock_fh:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX)
            try:
                old_pid = _read_pid(pid_file)
                # Write our PID before signaling `old_pid` so the exiting watcher can distinguish
                # a real replacement from an external SIGTERM (e.g. editor reload).
                tmp_file = pid_file.with_name(f".{pid_file.name}.{my_pid}.tmp")
                tmp_file.write_text(f"{my_pid}\n", encoding="utf-8")
                os.replace(tmp_file, pid_file)
                claimed = True
            finally:
                fcntl.flock(lock_fh.fileno(), fcntl.LOCK_UN)
    except OSError:
        pass

    _terminate_watcher_pid(old_pid, agent_id)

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
    stop_event: threading.Event | None = None,
    is_over: Callable[[], bool] = lambda: False,
    *,
    missed: dict[str, int],
) -> list[dict[str, Any]]:
    """Wait for messages and return them.

    `missed` receives the counts reported after a long absence. The server reports them only once, so
    the watcher then stops at once, even without a message.

    When `stop_event` is set (for example on SIGTERM from a newer watcher), any in-flight inbox
    poll finishes so read messages are never dropped, and the loop exits cleanly before the next
    poll or immediately from the inter-poll wait.

    Once `is_over` says yes, the conversation would not see the messages: stop without reading them.
    """
    cfg = load_config(config_path)
    resolved_id = agent_id or resolve_agent_id(client_type, cfg)
    hostname = short_hostname()
    bus = client or AgentBusClient(config_path=config_path)
    deadline = (time.monotonic() + timeout_seconds) if timeout_seconds else None

    while True:
        if stop_event is not None and stop_event.is_set():
            return []
        if is_over():
            return []
        try:
            inbox = bus.watch_messages(
                agent_id=resolved_id,
                limit=20,
                client_type=client_type,
                hostname=hostname,
            )
            messages: list[dict[str, Any]] = inbox.get("messages", [])
            missed.update(inbox.get("missed", {}))
            if messages or missed:
                return messages
        except AgentBusError as exc:
            sys.stderr.write(f"[agent-bus-watch] transient error: {exc}\n")

        if stop_event is not None and stop_event.is_set():
            return []
        if deadline is not None and time.monotonic() >= deadline:
            return []
        wait = max(0.2, poll_interval)
        if stop_event is not None:
            if stop_event.wait(wait):
                return []
        else:
            time.sleep(wait)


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

    client = CLIENTS.get(inferred_client)
    if client and not client.watcher:
        # This client is not woken when a background command ends: the watcher would mark messages as
        # read without anyone seeing them, and make agent-bus-wake back off.
        reason = "a background command does not wake the session"
        if client.wake == "service":
            reason = "agent-bus-wake wakes the session (wake=true)"
        sys.stderr.write(
            f"[agent-bus-watch] not useful with {client.label}: hooks deliver messages during turns, "
            f"and {reason}. Do not retry.\n"
        )
        sys.exit(2)

    cfg = load_config(args.config)
    resolved_id = args.agent_id
    if not resolved_id:
        caller = identify_caller(inferred_client, cfg)
        if not caller.identified:
            sys.stderr.write(
                "[agent-bus-watch] several sessions share this process: give the name of yours with --agent-id.\n"
            )
            sys.exit(2)
        resolved_id = caller.agent_id
    missed: dict[str, int] = {}
    scope = detect_ancestor_scope(inferred_client)
    conversation = window_conversation(inferred_client, cfg, scope)

    def has_left() -> bool:
        """Tell whether the window shows another conversation, after `/clear` for example."""
        shown = window_conversation(inferred_client, cfg, scope)
        return bool(conversation and shown) and shown != conversation

    stop_event = threading.Event()
    previous_sigterm = signal.getsignal(signal.SIGTERM)

    def _handle_sigterm(_signum: int, _frame: Any) -> None:
        stop_event.set()

    signal.signal(signal.SIGTERM, _handle_sigterm)
    try:
        with _claim_watcher_slot(resolved_id, cfg["config_dir"]) as pid_file:
            msgs = watch_once(
                client_type=inferred_client,
                agent_id=resolved_id,
                poll_interval=args.interval,
                timeout_seconds=args.timeout if args.timeout > 0 else None,
                config_path=args.config,
                missed=missed,
                stop_event=stop_event,
                is_over=lambda: has_ended(scope) or has_left(),
            )
    finally:
        signal.signal(signal.SIGTERM, previous_sigterm)
    if missed:
        print(missed_line(missed))
    if msgs:
        print(format_messages(resolved_id, msgs))
    elif stop_event.is_set():
        if _has_live_successor(pid_file, resolved_id):
            print("[agent-bus-watch] Replaced by a newer watcher of this session: do not start another one.")
        else:
            print("[agent-bus-watch] Stopped: start it again to stay reachable.")
    elif has_left():
        print(
            "[agent-bus-watch] Stopped: this window shows another conversation now. "
            f"Messages for `{resolved_id}` wait for the previous one. To be reachable, start a watcher with your own agent_id, from bus_list_agents."
        )
    elif not missed:
        print(f"[agent-bus-watch] no message for `{resolved_id}` before the timeout.")


if __name__ == "__main__":
    main()
