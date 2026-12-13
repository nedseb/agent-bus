"""Helper of the VS Code extension: which Copilot conversations to wake, and where VS Code keeps them.

The extension starts one helper per window. They exchange JSON lines:

- helper: `pending` (the complete list, each time it changes), `claimed` and `released` (answers),
  `unconfirmed` (no sign of the conversation after a wake-up);
- extension: `claim`, `release` before the text is sent or when giving up, `sent`; or `decline`.

The helper ends when its standard input closes. VS Code documents neither its database nor the address
of a conversation: when anything differs from what is expected, a conversation has no address and is not woken.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import selectors
import sqlite3
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .client import AgentBusClient, AgentBusError
from .config import short_hostname

CLIENT_TYPE = "copilot-vscode"
CLAIM_SECONDS = 60.0
CONFIRM_SECONDS = 20.0
_SESSION_URI = re.compile(r"copilotcli:/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


class UnreadableDatabase(Exception):
    """The database of VS Code is missing, or is not the one this version knows."""


class BusyDatabase(Exception):
    """VS Code is writing in its database: try again later."""


def find_conversation(db_path: Path, session_id: str) -> tuple[str, str] | None:
    """Return the address and the title of the conversation that runs a Copilot session, if VS Code has it."""
    try:
        conn = sqlite3.connect(f"{db_path.resolve().as_uri()}?mode=ro", uri=True, timeout=1.0)
        try:
            rows = conn.execute(
                """
                SELECT c.owner_session_uri, c.provider_data, s.payload
                FROM chats_v2 c JOIN sessions_v2 s ON s.session_uri = c.owner_session_uri
                WHERE instr(c.provider_data, ?) AND c.tombstoned = 0
                  -- The address of a conversation opens its main chat, not those of its subagents
                  AND c.chat_uri LIKE 'ahp-chat://default/%'
                """,
                (session_id,),
            ).fetchall()
        finally:
            conn.close()
    except sqlite3.Error as exc:
        if getattr(exc, "sqlite_errorcode", None) in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            raise BusyDatabase from exc
        raise UnreadableDatabase(str(exc)) from exc
    for uri, provider_data, payload in rows:
        try:
            if json.loads(provider_data)["sdkSessionId"] != session_id:
                continue
            title = json.loads(payload)["data"].get("summary")
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            raise UnreadableDatabase(f"unexpected content: {exc!r}") from exc
        if not _SESSION_URI.fullmatch(str(uri)):
            raise UnreadableDatabase("unexpected address of a conversation")
        if isinstance(title, str) and title.strip():
            return f"agent-host-{uri}", title
    return None


class VSCodeWake:
    def __init__(
        self,
        client: AgentBusClient,
        db_path: Path,
        folders: list[Path],
        send: Callable[[dict[str, Any]], None],
        hostname: str | None = None,
        grace_seconds: float = 5.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.client = client
        self.db_path = db_path
        self.folders = [f.resolve() for f in folders]
        self.hostname = hostname or short_hostname()
        self.grace_seconds = grace_seconds
        self._send = send
        self._clock = clock
        self._sent: list[dict[str, Any]] | None = []  # last list given to the extension; None: give it again
        self._used: set[tuple[str, int]] = set()  # a message never wakes twice
        self._claims: dict[str, dict[str, Any]] = {}
        self._last_activity: dict[str, float] = {}  # before the claim: a hook can be faster than `sent`
        self._unconfirmed: dict[str, tuple[float, float]] = {}  # agent: deadline, last activity before the wake-up
        self._bus_down = False

    def _in_window(self, agent: dict[str, Any]) -> bool:
        cwd = (agent.get("metadata") or {}).get("cwd")
        if not cwd:
            return False
        path = Path(cwd).resolve()
        return any(path.is_relative_to(folder) for folder in self.folders)

    def _pending(self) -> list[dict[str, Any]]:
        wakes = []
        for item in self.client.fetch_wake_pending(
            self.hostname, grace_seconds=self.grace_seconds, client_type=CLIENT_TYPE
        ):
            agent = item["agent"]
            messages = [
                m
                for m in item["messages"]
                if m["wake"]
                and m["to_agent"] != "all"
                and not m["to_agent"].startswith("#")
                and (agent["agent_id"], m["id"]) not in self._used
            ]
            if not messages or agent["status"] != "idle" or not self._in_window(agent):
                continue
            wake: dict[str, Any] = {
                "agent": agent["agent_id"],
                "ids": [m["id"] for m in messages],
                "last_seen": agent["last_seen"],
                "senders": sorted({m["from_agent"] for m in messages}),
            }
            try:
                found = find_conversation(self.db_path, str(agent["metadata"].get("session_id") or ""))
            except BusyDatabase:
                continue
            except UnreadableDatabase as exc:
                wake["problem"] = "unreadable"
                wake["detail"] = str(exc)
            else:
                if found:
                    wake["uri"], wake["title"] = found
                else:
                    wake["problem"] = "unknown"
            wakes.append(wake)
        return wakes

    def poll(self) -> None:
        """Tell the extension what changed. A bus that does not answer is reported once in the log."""
        try:
            self._confirm()
            wakes = self._pending()
        except AgentBusError as exc:
            if not self._bus_down:
                sys.stderr.write(f"bus not available: {exc}\n")
            self._bus_down = True
            wakes = []
        else:
            if self._bus_down:
                sys.stderr.write("bus available again\n")
            self._bus_down = False
        if wakes != self._sent:
            self._sent = wakes
            self._send({"type": "pending", "wakes": wakes})

    def handle(self, command: dict[str, Any]) -> None:
        agent = str(command.get("agent") or "")
        kind = command.get("type")
        if kind == "claim":
            wake = self._claim(agent)
            if wake is None:
                self._sent = None
            self._send({"type": "claimed", "agent": agent, "wake": wake})
        elif kind == "decline":
            self._use(agent, [int(i) for i in command.get("ids", [])])
            self.poll()
        elif kind == "release":
            self._send({"type": "released", "agent": agent, "ok": self._give_back(agent)})
        elif kind == "sent":
            self._unconfirmed[agent] = (self._clock() + CONFIRM_SECONDS, self._last_activity.pop(agent, 0.0))

    def _use(self, agent: str, ids: list[int]) -> None:
        self._used.update((agent, i) for i in ids)

    def _claim(self, agent: str) -> dict[str, Any] | None:
        """Reserve the messages of a conversation, unless they were read or it started to work meanwhile."""
        try:
            wake = next((w for w in self._pending() if w["agent"] == agent and "uri" in w), None)
            if wake is None:
                return None
            _, claimed = self.client.claim_messages(agent, wake["ids"], ttl_seconds=CLAIM_SECONDS)
        except AgentBusError as exc:
            sys.stderr.write(f"claim failed: {exc}\n")
            return None
        if not claimed:
            return None
        self._claims[agent] = {**wake, "ids": claimed}
        self._last_activity[agent] = float(wake["last_seen"])
        return self._claims[agent]

    def _give_back(self, agent: str) -> bool:
        """Make the messages readable again: the hooks of the conversation read them as soon as its turn starts."""
        claim = self._claims.pop(agent, None)
        if claim is None:
            return False
        self._use(agent, claim["ids"])
        return self._release(agent, claim["ids"])

    def _release(self, agent: str, ids: list[int]) -> bool:
        try:
            self.client.release_claims(agent, ids)
            return True
        except AgentBusError as exc:
            sys.stderr.write(f"release failed, the messages come back in {CLAIM_SECONDS:.0f} s: {exc}\n")
            return False

    def _last_seen(self, agent: str) -> float:
        agents = self.client.list_agents(online_only=False)
        return next((float(a["last_seen"]) for a in agents if a["agent_id"] == agent), 0.0)

    def _confirm(self) -> None:
        for agent, (deadline, before) in list(self._unconfirmed.items()):
            if self._last_seen(agent) > before:
                del self._unconfirmed[agent]
            elif self._clock() >= deadline:
                del self._unconfirmed[agent]
                self._send({"type": "unconfirmed", "agent": agent})

    def close(self) -> None:
        for agent, claim in self._claims.items():
            self._release(agent, claim["ids"])
        self._claims.clear()


def run(wake: VSCodeWake, fd: int, interval: float) -> None:
    """Poll the bus and obey the extension until `fd` closes."""
    selector = selectors.DefaultSelector()
    selector.register(fd, selectors.EVENT_READ)
    buffer = b""
    next_poll = 0.0
    try:
        while True:
            if (now := time.monotonic()) >= next_poll:
                wake.poll()
                next_poll = now + interval
            if not selector.select(max(0.0, next_poll - time.monotonic())):
                continue
            data = os.read(fd, 65536)
            if not data:
                return
            *lines, buffer = (buffer + data).split(b"\n")
            for line in lines:
                if line.strip():
                    wake.handle(json.loads(line))
    finally:
        wake.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Helper of the agent-bus extension for VS Code.")
    parser.add_argument("--db", required=True, type=Path, help="agent-host.db of VS Code")
    parser.add_argument("--folder", action="append", default=[], type=Path, help="Folder open in the window")
    parser.add_argument("--interval", type=float, default=3.0, help="Polling interval in seconds (default: 3)")
    parser.add_argument("--config", default=None, help="Path to config.json")
    args = parser.parse_args()

    def send(event: dict[str, Any]) -> None:
        print(json.dumps(event), flush=True)

    wake = VSCodeWake(AgentBusClient(config_path=args.config), args.db, args.folder, send)
    with contextlib.suppress(KeyboardInterrupt, BrokenPipeError):
        run(wake, sys.stdin.fileno(), max(0.5, args.interval))


if __name__ == "__main__":
    main()
