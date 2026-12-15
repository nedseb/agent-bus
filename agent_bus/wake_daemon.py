"""Local wake daemon that wakes idle sessions when wake=True messages arrive.

- Claude Code: `claude --resume <id> -p` (separate process, invisible in an open window).
- Codex: `codex queue --thread <id>` (the process holding the thread runs the turn, so the
  open conversation shows it and the context is not split).
"""

from __future__ import annotations

import argparse
import contextlib
import os
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .client import AgentBusClient, AgentBusError
from .clients import WAKEABLE_CLIENTS
from .config import load_config, short_hostname
from .session_state import ONLINE_SECONDS
from .wake_text import build_wake_prompt, wake_rules_for

DEFAULT_ALLOWED_TOOLS = (
    "mcp__agent-bus__bus_send_message,"
    "mcp__agent-bus__bus_list_agents,"
    "mcp__agent-bus__bus_check_inbox,"
    "mcp__agent-bus__bus_history,"
    "mcp__agent-bus__bus_register,"
    "mcp__agent-bus__bus_list_topics,"
    "mcp__agent-bus__bus_join_topic,"
    "mcp__agent-bus__bus_leave_topic,"
    "mcp__agent-bus__bus_waiting_for_user"
)


# As long as a session can be woken: after that, an unstarted message goes back to unread.
CODEX_QUEUE_TTL_SECONDS = 86400.0


def _resolve_bin(name: str, explicit: str | None = None) -> str:
    if explicit:
        return explicit
    found = shutil.which(name)
    if found:
        return found
    for candidate in (
        Path.home() / ".local" / "bin" / name,
        Path.home() / ".npm-global" / "bin" / name,
        Path("/usr/local/bin") / name,
    ):
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate)
    return name


def _log(text: str) -> None:
    sys.stderr.write(f"[agent-bus-wake] {text}\n")


@dataclass(frozen=True)
class _Wake:
    """One session to wake, with the messages claimed for it."""

    agent_id: str
    client_type: str
    session_id: str
    cwd: str
    messages: list[dict[str, Any]]
    claimed_at: float

    @property
    def ids(self) -> list[int]:
        """The numbers of the messages, reminders included: acknowledging a question also confirms its reminder."""
        return [int(m["id"]) for m in self.messages]

    @property
    def plain_ids(self) -> list[int]:
        return [int(m["id"]) for m in self.messages if "reminder" not in m]

    @property
    def reminder_ids(self) -> list[int]:
        return [int(m["reminder"]) for m in self.messages if "reminder" in m]


def _attempt_key(agent_id: str, message: dict[str, Any]) -> tuple[str, str]:
    """Attempts are counted per message, and per reminder: a reminder gives new attempts."""
    return (agent_id, f"r{message['reminder']}" if "reminder" in message else f"m{message['id']}")


class WakeDaemon:
    """Polls /api/wake/pending for this host and wakes idle Claude Code and Codex sessions."""

    def __init__(
        self,
        client: AgentBusClient,
        hostname: str | None = None,
        grace_seconds: float = 5.0,
        busy_ttl_seconds: float = ONLINE_SECONDS,
        max_idle_age_seconds: float = 86400.0,
        max_concurrent_wakes: int = 3,
        wake_timeout: int = 120,
        claude_bin: str | None = None,
        codex_bin: str | None = None,
        copilot_bin: str | None = None,
        allowed_tools: str = DEFAULT_ALLOWED_TOOLS,
        dry_run: bool = False,
        config: dict[str, Any] | None = None,
        max_retries: int = 3,
        retry_backoff_seconds: float = 10.0,
        runner: Callable[[list[str], str, int, dict[str, str]], int] | None = None,
    ) -> None:
        self.client = client
        self.hostname = hostname or short_hostname()
        self.grace_seconds = grace_seconds
        self.busy_ttl_seconds = busy_ttl_seconds
        self.max_idle_age_seconds = max_idle_age_seconds
        self.max_concurrent_wakes = max(1, max_concurrent_wakes)
        self.wake_timeout = wake_timeout
        self.claude_bin = _resolve_bin("claude", claude_bin)
        self.codex_bin = _resolve_bin("codex", codex_bin)
        self.copilot_bin = _resolve_bin("copilot", copilot_bin)
        self.allowed_tools = allowed_tools
        self.dry_run = dry_run
        self.config = config or {}
        self.max_retries = max(1, max_retries)
        self.retry_backoff_seconds = max(0.0, retry_backoff_seconds)
        self._runner = runner or self._default_runner
        self._lock = threading.Lock()
        self._in_flight: set[str] = set()
        # _attempt_key -> (attempt_count, next_retry_monotonic)
        self._attempts: dict[tuple[str, str], tuple[int, float]] = {}

    @staticmethod
    def _default_runner(cmd: list[str], cwd: str, timeout: int, extra_env: dict[str, str]) -> int:
        env = os.environ.copy()
        local_bin = str(Path.home() / ".local" / "bin")
        path_parts = env.get("PATH", "").split(os.pathsep) if env.get("PATH") else []
        if local_bin not in path_parts:
            env["PATH"] = os.pathsep.join([local_bin, *path_parts]) if path_parts else local_bin
        env.update(extra_env)
        proc = subprocess.run(
            cmd,
            cwd=cwd,
            env=env,
            timeout=timeout,
            capture_output=True,
            text=True,
            check=False,
        )
        if proc.returncode != 0:
            _log(f"{Path(cmd[0]).name} exit={proc.returncode}: {proc.stderr.strip()[:400]}")
        return proc.returncode

    def poll_once(self, async_exec: bool = True) -> int:
        """Check for pending wake messages on this host and trigger wakes. Returns count triggered."""
        pending: list[dict[str, Any]] = []
        try:
            for wakeable in WAKEABLE_CLIENTS:
                pending.extend(
                    self.client.fetch_wake_pending(
                        hostname=self.hostname,
                        grace_seconds=self.grace_seconds,
                        client_type=wakeable,
                        busy_ttl_seconds=self.busy_ttl_seconds,
                        max_idle_age_seconds=self.max_idle_age_seconds,
                        reminders=True,
                    )
                )
        except AgentBusError as exc:
            _log(f"connection error: {exc}")
            return 0

        triggered = 0
        for item in pending:
            with self._lock:
                if len(self._in_flight) >= self.max_concurrent_wakes:
                    break
            wake = self._prepare(
                item.get("agent") or {}, [*(item.get("messages") or []), *(item.get("reminders") or [])]
            )
            if wake is None:
                continue
            triggered += 1
            if async_exec:
                threading.Thread(target=self._run, args=(wake,), daemon=True).start()
            else:
                self._run(wake)
        return triggered

    def _prepare(self, agent: dict[str, Any], messages: list[dict[str, Any]]) -> _Wake | None:
        """Choose the messages to deliver and claim them. Return None when there is nothing to do now."""
        if not messages:
            return None
        agent_id = str(agent.get("agent_id", ""))
        client_type = str(agent.get("client_type") or "claude")
        meta = agent.get("metadata") or {}
        session_id = str(meta.get("session_id") or "").strip()
        cwd = str(meta.get("cwd") or "").strip()
        if not session_id:
            _log(f"{agent_id} has no recorded session_id yet; wake skipped.")
            return None

        with self._lock:
            if session_id in self._in_flight:
                return None
            due = [m for m in messages if self._is_due(_attempt_key(agent_id, m))]
            if not due:
                return None
            self._in_flight.add(session_id)

        claimed_at = 0.0
        if not self.dry_run:
            # A queued Codex message stays reserved until its turn starts: the hook then marks it as read.
            ttl = CODEX_QUEUE_TTL_SECONDS if client_type == "codex" else float(self.wake_timeout + 60)
            claimed: list[int] = []
            reminded: list[int] = []
            plain = [int(m["id"]) for m in due if "reminder" not in m]
            reminders = [int(m["reminder"]) for m in due if "reminder" in m]
            try:
                if plain:
                    claimed_at, claimed = self.client.claim_messages(agent_id, plain, ttl_seconds=ttl)
                if reminders:
                    claimed_at, reminded = self.client.claim_reminders(agent_id, reminders, ttl_seconds=ttl)
            except AgentBusError as exc:
                _log(f"claim failed for {agent_id}: {exc}")
            due = [m for m in due if (int(m["reminder"]) in reminded if "reminder" in m else int(m["id"]) in claimed)]
            if not due:  # another daemon was faster
                self._finish(session_id)
                return None
        run_cwd = cwd if (cwd and Path(cwd).is_dir()) else str(Path.home())
        return _Wake(agent_id, client_type, session_id, run_cwd, due, claimed_at)

    def _is_due(self, key: tuple[str, str]) -> bool:
        attempts, next_retry = self._attempts.get(key, (0, 0.0))
        return attempts < self.max_retries and time.monotonic() >= next_retry

    def _finish(self, session_id: str) -> None:
        with self._lock:
            self._in_flight.discard(session_id)

    def _command(self, wake: _Wake) -> list[str]:
        rules = wake_rules_for(wake.client_type, self.config)
        prompt = build_wake_prompt(wake.agent_id, wake.messages, wake.client_type, rules)
        if wake.client_type == "codex":
            # Exit 0 means "queued": Codex runs it at once if idle, at the end of the
            # current turn if busy, or when the conversation is next opened.
            return [self.codex_bin, "queue", "--thread", wake.session_id, "--message", prompt]
        if wake.client_type == "copilot-cli":
            # Allow only agent-bus MCP tools; deny shell, file write/read and URL fetch.
            # Use --resume=<id> because --resume takes an optional value in copilot CLI.
            denied = [part for tool in ("shell", "write", "read", "url") for part in ("--deny-tool", tool)]
            resume = f"--resume={wake.session_id}"
            return [self.copilot_bin, resume, "-p", prompt, "--allow-tool", "agent-bus", *denied]
        return [self.claude_bin, "--resume", wake.session_id, "-p", prompt, "--allowedTools", self.allowed_tools]

    def _run(self, wake: _Wake) -> None:
        try:
            command = self._command(wake)
            if self.dry_run:
                _log(f"[dry-run] cwd={wake.cwd} cmd={command}")
                return
            _log(f"waking {wake.agent_id} (session={wake.session_id}) in {wake.cwd}")
            extra_env = {"AGENT_BUS_IN_WAKE": "1"}
            try:
                code = self._runner(command, wake.cwd, self.wake_timeout, extra_env)
            except subprocess.TimeoutExpired:
                _log(f"timeout ({self.wake_timeout}s) for {wake.agent_id} ({wake.session_id})")
                self._failed(wake, "timeout")
            except OSError as exc:
                _log(f"cannot start {Path(command[0]).name}: {exc}")
                self._failed(wake, str(exc))
            else:
                if code == 0:
                    self._succeeded(wake)
                else:
                    self._failed(wake, f"exit={code}")
        finally:
            self._finish(wake.session_id)

    def _succeeded(self, wake: _Wake) -> None:
        # Codex: the hook of the queued turn marks the messages as read, and the turn
        # is visible in its own conversation, so it needs no summary.
        if wake.client_type != "codex":
            try:
                self.client.ack_messages(wake.agent_id, wake.ids)
                self.client.record_wake_note(wake.agent_id, wake.messages, wake.claimed_at)
            except AgentBusError as exc:
                _log(f"ack/note failed for {wake.agent_id}: {exc}")
        self._forget_attempts(wake.agent_id, wake.messages)

    def _failed(self, wake: _Wake, reason: str) -> None:
        # Messages that the woken session answered before timing out/exiting non-zero are
        # marked read instead of retried (prevents duplicate replies!).
        answered: list[int] = []
        try:
            if wake.plain_ids:
                released = self.client.release_claims(
                    wake.agent_id, wake.plain_ids, only_if_no_reply_since=wake.claimed_at
                )
                # Servers up to 1.1 mark the whole batch and do not list the messages
                answered = released.get("promoted_ids", wake.plain_ids if released.get("promoted_to_read") else [])
            if wake.reminder_ids:
                # A reminder that the session answered no longer waits: the bus leaves it out
                self.client.release_reminders(wake.agent_id, wake.reminder_ids)
        except AgentBusError as exc:
            _log(f"release failed for {wake.agent_id}: {exc}")

        handled = [m for m in wake.messages if "reminder" not in m and int(m["id"]) in answered]
        if handled:
            _log(f"{wake.agent_id} already replied to {answered} despite {reason}; not retried.")
            with contextlib.suppress(AgentBusError):
                self.client.record_wake_note(wake.agent_id, handled, wake.claimed_at)
            self._forget_attempts(wake.agent_id, handled)

        now = time.monotonic()
        with self._lock:
            for message in (m for m in wake.messages if m not in handled):
                key = _attempt_key(wake.agent_id, message)
                attempts = self._attempts.get(key, (0, 0.0))[0] + 1
                delay = min(60.0, self.retry_backoff_seconds * (2 ** (attempts - 1)))
                self._attempts[key] = (attempts, now + delay)
                if attempts >= self.max_retries:
                    _log(
                        f"giving up waking {wake.agent_id} for message #{message['id']} after "
                        f"{attempts} failure(s) ({reason}); the message stays unread."
                    )

    def _forget_attempts(self, agent_id: str, messages: list[dict[str, Any]]) -> None:
        with self._lock:
            for message in messages:
                self._attempts.pop(_attempt_key(agent_id, message), None)

    def run_forever(self, poll_interval: float = 3.0) -> None:
        sys.stderr.write(
            f"[agent-bus-wake] Listening for host={self.hostname} "
            f"(grace={self.grace_seconds}s, interval={poll_interval}s, dry_run={self.dry_run})\n"
        )
        try:
            while True:
                self.poll_once(async_exec=True)
                time.sleep(max(0.5, poll_interval))
        except KeyboardInterrupt:
            sys.stderr.write("\n[agent-bus-wake] Stopped.\n")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Wake idle local Claude Code and Codex sessions when wake=True messages arrive on agent-bus."
    )
    parser.add_argument("--config", default=None, help="Path to config.json")
    parser.add_argument("--hostname", default=None, help="Override hostname (default: local short hostname)")
    parser.add_argument("--interval", type=float, default=3.0, help="Polling interval in seconds (default: 3.0)")
    parser.add_argument("--grace", type=float, default=5.0, help="Idle grace period in seconds (default: 5.0)")
    parser.add_argument("--wake-timeout", type=int, default=120, help="Subprocess timeout in seconds (default: 120)")
    parser.add_argument("--once", action="store_true", help="Run a single poll cycle and exit")
    parser.add_argument("--dry-run", action="store_true", help="Log wake commands without running them")
    args = parser.parse_args()

    client = AgentBusClient(config_path=args.config)
    daemon = WakeDaemon(
        client=client,
        hostname=args.hostname,
        grace_seconds=args.grace,
        wake_timeout=args.wake_timeout,
        dry_run=args.dry_run,
        config=load_config(args.config),
    )
    if args.once:
        daemon.poll_once(async_exec=False)
    else:
        daemon.run_forever(poll_interval=args.interval)


if __name__ == "__main__":
    main()
