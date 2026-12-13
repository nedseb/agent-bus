"""Helper of the VS Code extension: which Copilot conversations to wake, and where VS Code keeps them.

The extension starts one helper per window. They exchange JSON lines:

- helper: `pending` (the complete list, each time it changes), `claimed` and `checked` (answers),
  `unconfirmed` (no sign of the conversation after a wake-up);
- extension: `claim`, `check` just before sending, then `sent`; `undo` to be asked again; or `decline`.

A message is used for one attempt at most, in all the windows and after a restart of VS Code: the last one used
is written in a file. The messages themselves stay readable all the time.

The helper ends when its standard input closes. VS Code documents neither its database nor the address
of a conversation: when anything differs from what is expected, a conversation has no address and is not woken.
"""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import json
import os
import re
import selectors
import sqlite3
import sys
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from .client import AgentBusClient, AgentBusError
from .config import load_config, short_hostname

CLIENT_TYPE = "copilot-vscode"
CONFIRM_SECONDS = 20.0
USED_FILE = "vscode-wakes.json"
USED_SECONDS = 30 * 86400.0
_SESSION_URI = re.compile(r"copilotcli:/[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")


class UnreadableDatabase(Exception):
    """The database of VS Code is missing, or is not the one this version knows."""


class BusyDatabase(Exception):
    """VS Code is writing in its database: try again later."""


def find_conversation(db_path: Path, session_id: str) -> tuple[str, str, bool] | None:
    """Return the address of the conversation that runs a Copilot session, its title, and whether another has it too."""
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
            titles = (
                conn.execute("SELECT payload FROM sessions_v2 WHERE session_uri != ?", (rows[0][0],)) if rows else ()
            )
            others = [payload for (payload,) in titles]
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
            return f"agent-host-{uri}", title, any(_title(other) == title.split() for other in others)
    return None


def _title(payload: str) -> list[str] | None:
    """Words of the title of another conversation; what is unreadable there does not matter."""
    try:
        return str(json.loads(payload)["data"].get("summary") or "").split()
    except (ValueError, TypeError, KeyError, AttributeError):
        return None


class VSCodeWake:
    def __init__(
        self,
        client: AgentBusClient,
        db_path: Path,
        folders: list[Path],
        state_dir: Path,
        send: Callable[[dict[str, Any]], None],
        hostname: str | None = None,
        grace_seconds: float = 5.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.client = client
        self.db_path = db_path
        self.folders = [f.resolve() for f in folders]
        self.used_path = state_dir / USED_FILE
        self.hostname = hostname or short_hostname()
        self.grace_seconds = grace_seconds
        self._send = send
        self._clock = clock
        self._sent: list[dict[str, Any]] | None = []  # last list given to the extension; None: give it again
        self._claims: dict[str, dict[str, Any]] = {}
        self._before: dict[str, int] = {}  # last message used before the claim, for `undo`
        self._unconfirmed: dict[str, tuple[float, float]] = {}  # agent: deadline, last activity before the wake-up
        self._bus_down = False

    def _in_window(self, agent: dict[str, Any]) -> bool:
        cwd = (agent.get("metadata") or {}).get("cwd")
        if not cwd:
            return False
        path = Path(cwd).resolve()
        return any(path.is_relative_to(folder) for folder in self.folders)

    @contextlib.contextmanager
    def _used(self) -> Iterator[dict[str, list[float]]]:
        """Last message used for each agent and when, shared by the windows; saved at the end of the block."""
        with self.used_path.with_suffix(".lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            try:
                used = dict(json.loads(self.used_path.read_text(encoding="utf-8")))
            except (OSError, ValueError, TypeError):
                used = {}
            yield used
            now = time.time()
            kept = {agent: mark for agent, mark in used.items() if now - mark[1] < USED_SECONDS}
            new = self.used_path.with_suffix(".tmp")
            new.write_text(json.dumps(kept), encoding="utf-8")
            os.replace(new, self.used_path)

    def _last_used(self) -> dict[str, int]:
        try:
            used = json.loads(self.used_path.read_text(encoding="utf-8"))
            return {agent: int(mark[0]) for agent, mark in used.items()}
        except (OSError, ValueError, TypeError, AttributeError, IndexError):
            return {}  # nothing used yet, or a damaged file

    def _use(self, agent: str, last_id: int) -> bool:
        """Reserve the messages up to `last_id`; False if another window has already done it."""
        with self._used() as used:
            before = int(used.get(agent, [0, 0])[0])
            if before >= last_id:
                return False
            self._before[agent] = before
            used[agent] = [last_id, time.time()]
        return True

    def _pending(self, include_used: bool = False) -> list[dict[str, Any]]:
        wakes = []
        last_used = {} if include_used else self._last_used()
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
                and m["id"] > last_used.get(agent["agent_id"], 0)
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
                    wake["uri"], wake["title"], wake["shared"] = found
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
        elif kind == "check":
            self._send({"type": "checked", "agent": agent, "ok": self._still_waits(agent)})
        elif kind == "sent" and agent in self._claims:
            self._unconfirmed[agent] = (self._clock() + CONFIRM_SECONDS, float(self._claims[agent]["last_seen"]))
        elif kind == "undo" and agent in self._claims:
            with contextlib.suppress(OSError):
                self._undo(agent)
            self.poll()
        elif kind == "decline" and command.get("ids"):
            with contextlib.suppress(OSError):
                self._use(agent, max(int(i) for i in command["ids"]))
            self.poll()

    def _claim(self, agent: str) -> dict[str, Any] | None:
        """Reserve the wake-up of a conversation, unless its messages were read or it started to work meanwhile."""
        try:
            wake = next((w for w in self._pending() if w["agent"] == agent and "uri" in w), None)
            if wake is None or not self._use(agent, max(wake["ids"])):
                return None
        except (AgentBusError, OSError) as exc:
            sys.stderr.write(f"claim failed: {exc}\n")
            return None
        self._claims[agent] = wake
        return wake

    def _still_waits(self, agent: str) -> bool:
        """The conversation is still idle, with the same address, and has not read its messages."""
        claim = self._claims.get(agent)
        try:
            now = next((w for w in self._pending(include_used=True) if w["agent"] == agent), None)
        except AgentBusError as exc:
            sys.stderr.write(f"check failed: {exc}\n")
            return False
        return bool(claim and now and now.get("uri") == claim["uri"] and set(claim["ids"]) & set(now["ids"]))

    def _undo(self, agent: str) -> None:
        claim = self._claims.pop(agent)
        with self._used() as used:
            if int(used.get(agent, [0, 0])[0]) == max(claim["ids"]):
                used[agent] = [self._before[agent], time.time()]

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


def run(wake: VSCodeWake, fd: int, interval: float) -> None:
    """Poll the bus and obey the extension until `fd` closes."""
    selector = selectors.DefaultSelector()
    selector.register(fd, selectors.EVENT_READ)
    buffer = b""
    next_poll = 0.0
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


def main() -> None:
    parser = argparse.ArgumentParser(description="Helper of the agent-bus extension for VS Code.")
    parser.add_argument("--db", required=True, type=Path, help="agent-host.db of VS Code")
    parser.add_argument("--folder", action="append", default=[], type=Path, help="Folder open in the window")
    parser.add_argument("--interval", type=float, default=3.0, help="Polling interval in seconds (default: 3)")
    parser.add_argument("--config", default=None, help="Path to config.json")
    args = parser.parse_args()

    def send(event: dict[str, Any]) -> None:
        print(json.dumps(event), flush=True)

    state_dir = Path(load_config(args.config)["config_dir"])
    wake = VSCodeWake(AgentBusClient(config_path=args.config), args.db, args.folder, state_dir, send)
    with contextlib.suppress(KeyboardInterrupt, BrokenPipeError):
        run(wake, sys.stdin.fileno(), max(0.5, args.interval))


if __name__ == "__main__":
    main()
