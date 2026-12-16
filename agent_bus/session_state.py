"""What the bus knows of a session at a given time: its last contact, what it does, and whether it can be woken.

These rules are here only, with the words of GLOSSARY.md. The bus sees a session through what its hooks, its tools and its
watcher send. `presence` adds whether it is still open.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any

from .clients import client_facts

ONLINE_SECONDS = 900.0  # past this delay, a session at work was probably interrupted
REACHABLE_SECONDS = 86400.0  # past this delay, a session that is not known to be open is absent
WATCHING_SECONDS = 15.0  # a watcher polls every 2 seconds


def load_metadata(raw: str | None) -> dict[str, Any]:
    try:
        meta = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        return {}
    return meta if isinstance(meta, dict) else {}


@dataclass(frozen=True)
class SessionState:
    """The state of a session. `status` is what it last reported: 'busy', 'idle', or a word that says neither."""

    client: str
    status: str
    silent: float  # seconds since its last contact
    watching: bool  # an `agent-bus-watch` listens for it
    # What the signs of life of its client say: 'open' (this conversation is), 'client' (the client is, with several
    # conversations), 'closed', or nothing
    presence: str = ""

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

    @classmethod
    def of_names(cls, names: Sequence[sqlite3.Row | Mapping[str, Any]], now: float) -> SessionState:
        """Read every row of a session, its current name at the end. Only its last contact comes from all of them."""
        states = [cls.of(name, now) for name in names]
        return replace(states[-1], silent=min(state.silent for state in states))

    @property
    def online(self) -> bool:
        """Whether the session is open, or was a short time ago when nothing says it."""
        return self.activity not in ("client_open", "offline")

    @property
    def in_use(self) -> bool:
        """Whether the page lists the session among those in use: an open client says little of a conversation, and
        one that is silent for a day is no longer in use."""
        return self.online or (self.activity == "client_open" and self.reachable)

    @property
    def reachable(self) -> bool:
        """Whether agents can write to this session, and messages to a topic or to everyone are for it too."""
        return self.presence == "open" or self.silent <= REACHABLE_SECONDS

    @property
    def _long_silent(self) -> bool:
        return self.silent > ONLINE_SECONDS

    @property
    def activity(self) -> str:
        """Return 'working', 'watching', 'idle', 'unreported', 'client_open' or 'offline'."""
        if self.presence == "closed":
            return "offline"
        if self._long_silent and self.presence != "open":
            return "client_open" if self.presence == "client" else "offline"
        if self.status == "busy":
            return "unreported" if self._long_silent else "working"
        if self.watching:
            return "watching"
        return "idle" if self.status == "idle" else "unreported"

    @property
    def wake(self) -> str:
        """Tell which messages can wake the session now: those to a 'group' and to it, only 'direct' ones, or none.

        As for the wake daemon, only what the session reported and its last contact count, not whether it is open.
        """
        if self.silent > REACHABLE_SECONDS or self.watching:
            return ""
        woken_by = client_facts(self.client).wake
        if woken_by == "service":
            interrupted = self.status == "busy" and self._long_silent
            return "group" if self.status == "idle" or interrupted else ""
        # The VS Code extension leaves out messages to groups
        return "direct" if woken_by == "extension" and self.status == "idle" else ""

    def wake_due(self, grace_seconds: float, busy_ttl_seconds: float, max_idle_age_seconds: float) -> bool:
        """Tell whether a wake daemon may wake the session, whatever its client: each daemon asks for its own clients.

        A watcher wakes the open window instead. A session at work for `busy_ttl_seconds` without any contact is
        considered as interrupted.
        """
        waits = {"idle": grace_seconds, "busy": busy_ttl_seconds}
        if self.watching or self.status not in waits:
            return False
        return waits[self.status] <= self.silent <= max_idle_age_seconds
