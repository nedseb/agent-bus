"""Whether a session is still open: its client gives a sign of life through its tool server, which ends with it.

A sign names a process of the client, because the tool server does not know the conversation before its first call, nor
after `/clear`. Hooks and tool calls name the same process, which links it to its conversations. Signs only say what is
open: they never say who calls, and they are not contacts.
"""

from __future__ import annotations

import sqlite3
import sys
import threading
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any, Protocol

from .client import AgentBusClient
from .clients import client_facts
from .config import detect_ancestor_scope, short_hostname
from .session_state import SessionState

SIGN_SECONDS = 30.0
LOST_SECONDS = 90.0  # two signs can be lost
KEPT_SECONDS = 30 * 86400.0  # a computer that slept for days finds its links again
MAX_PROCESS = 200

Row = sqlite3.Row | Mapping[str, Any]


# On the machine of the session


def client_process(client_type: str) -> str:
    """Return the name of the process of the client that runs this program, or "" when it is not found."""
    scope = detect_ancestor_scope(client_type)
    return f"{short_hostname()}/{client_type}/{scope}" if scope else ""


class _Bus(Protocol):
    def sign_of_life(self, process: str) -> None: ...


def sign_regularly(bus: _Bus, process: str, stop: threading.Event) -> None:
    while True:
        try:
            bus.sign_of_life(process)
        except Exception as exc:  # the bus is stopped, or older: the tools must go on
            print(f"[agent-bus] No sign of life: {exc}", file=sys.stderr)
        if stop.wait(SIGN_SECONDS):
            return


def start_signs(client_type: str, config_path: str | None) -> threading.Event | None:
    """Give signs of life in the background until the returned event is set, if the client is found."""
    process = client_process(client_type)
    if not process:
        return None
    stop = threading.Event()
    bus = AgentBusClient(config_path=config_path)  # its own: tool calls change the session of theirs
    threading.Thread(target=sign_regularly, args=(bus, process, stop), daemon=True).start()
    return stop


# On the server


def _check(process: str) -> str:
    if not process or len(process) > MAX_PROCESS:
        raise ValueError("process is required.")
    return process


def sign(conn: sqlite3.Connection, process: str, now: float) -> None:
    conn.execute("INSERT OR REPLACE INTO client_processes (process, signed_at) VALUES (?, ?)", (_check(process), now))


def link(conn: sqlite3.Connection, process: str, session_key: str, now: float) -> None:
    """Say that a process now has this conversation."""
    conn.execute(
        "INSERT OR REPLACE INTO process_sessions (process, session_key, linked_at) VALUES (?, ?, ?)",
        (_check(process), session_key, now),
    )


def forget(conn: sqlite3.Connection, now: float) -> None:
    """Forget the processes that gave no sign and had no contact for a long time."""
    before = (now - KEPT_SECONDS,)
    conn.execute("DELETE FROM client_processes WHERE signed_at < ?", before)
    conn.execute(
        "DELETE FROM process_sessions WHERE linked_at < ? AND process NOT IN (SELECT process FROM client_processes)",
        before,
    )


@dataclass
class _Found:
    presence: str = ""  # 'open' or 'client', as in SessionState
    ended: float = 0.0  # last time that a process had this conversation


class Signs:
    """What the signs of life say at a given time."""

    def __init__(self, now: float, found: dict[str, _Found]) -> None:
        self._now = now
        self._found = found

    @property
    def open_sessions(self) -> set[str]:
        return {key for key, found in self._found.items() if found.presence == "open"}

    def state(self, *names: Row) -> SessionState:
        """Return the state of a session from its rows of the table `agents`, its current name at the end."""
        state = SessionState.of_names(names, self._now)
        found = self._found.get(names[-1]["session_key"])
        if found is None:
            return state
        if found.presence:
            return replace(state, presence=found.presence)
        # A later contact shows that the client runs without its tool server: the signs say nothing
        return replace(state, presence="closed" if self._now - state.silent <= found.ended + LOST_SECONDS else "")


def read(conn: sqlite3.Connection, now: float) -> Signs:
    """Read the signs of life. Processes that never gave one are left out."""
    rows = conn.execute(
        """
        SELECT s.process, s.session_key, s.linked_at, p.signed_at
        FROM process_sessions s JOIN client_processes p ON p.process = s.process
        ORDER BY s.linked_at DESC, s.rowid DESC
        """
    ).fetchall()
    found: dict[str, _Found] = {}
    replaced: dict[str, float] = {}  # when each process had another conversation after the one being read
    for row in rows:
        session = found.setdefault(row["session_key"], _Found())
        alone = client_facts(row["process"].split("/")[1]).one_at_a_time if row["process"].count("/") else False
        since = replaced.get(row["process"])
        replaced[row["process"]] = row["linked_at"]
        if alone and since is not None:
            session.ended = max(session.ended, since)
        elif row["signed_at"] < now - LOST_SECONDS:
            session.ended = max(session.ended, row["signed_at"])
        elif alone:
            session.presence = "open"
        else:
            session.presence = "client"
    return Signs(now, found)
