"""What the bus knows of a session at a given time: its last contact, what it does, and whether it can be woken.

These rules are here only, with the words of GLOSSARY.md. The bus sees a session through what its hooks, its tools and its watcher send: nothing says
yet whether it is still open.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

ONLINE_SECONDS = 900.0
REACHABLE_SECONDS = 86400.0  # sessions never sign off: past this delay, messages to groups no longer reach them
WATCHING_SECONDS = 15.0  # a watcher polls every 2 seconds
WAKEABLE_CLIENTS = ("claude", "codex", "copilot-cli")
WAKEABLE_DIRECTLY = ("copilot-vscode",)  # by the VS Code extension, which leaves out messages to groups


def load_metadata(raw: str | None) -> dict[str, Any]:
    try:
        meta = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        return {}
    return meta if isinstance(meta, dict) else {}


@dataclass(frozen=True)
class SessionState:
    """The state of a session under one of its names. `status` is what it last reported: 'active' says nothing."""

    client: str
    status: str
    silent: float  # seconds since its last contact
    watching: bool  # an `agent-bus-watch` listens for it

    @classmethod
    def of(cls, agent: sqlite3.Row | Mapping[str, Any], now: float) -> SessionState:
        """Read a row of the table `agents`."""
        watched = load_metadata(agent["metadata"]).get("watching_at")
        return cls(
            client=agent["client_type"],
            status=agent["status"],
            silent=now - float(agent["last_seen"]),
            watching=isinstance(watched, (int, float)) and now - watched <= WATCHING_SECONDS,
        )

    @property
    def online(self) -> bool:
        return self.silent <= ONLINE_SECONDS

    @property
    def reachable(self) -> bool:
        """Whether a message to a topic or to everyone is for this session too."""
        return self.silent <= REACHABLE_SECONDS

    @property
    def activity(self) -> str:
        """Return 'working', 'watching', 'idle' or 'offline'."""
        if not self.online:
            return "offline"
        if self.status == "busy":
            return "working"
        return "watching" if self.watching else "idle"

    @property
    def wake(self) -> str:
        """Tell which messages can wake the session now: those to a 'group' and to it, only 'direct' ones, or none."""
        if self.status != "idle" or not self.reachable or self.watching:
            return ""
        if self.client in WAKEABLE_CLIENTS:
            return "group"
        return "direct" if self.client in WAKEABLE_DIRECTLY else ""

    def wake_due(self, grace_seconds: float, busy_ttl_seconds: float, max_idle_age_seconds: float) -> bool:
        """Tell whether a wake daemon may wake the session, whatever its client: each daemon asks for its own clients.

        A watcher wakes the open window instead. A session at work for `busy_ttl_seconds` without any contact is
        considered as interrupted.
        """
        waits = {"idle": grace_seconds, "busy": busy_ttl_seconds}
        if self.watching or self.status not in waits:
            return False
        return waits[self.status] <= self.silent <= max_idle_age_seconds
