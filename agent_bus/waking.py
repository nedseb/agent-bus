"""Who the user can wake, and why not: the rule that the page announces, and that sending applies again.

The recipients come from the rule used when a message is sent: `topics.recipients` for a topic or everyone,
`address.find_recipient` for one session. A session is wakeable when the bus could wake it now (`SessionState.wake`),
when the bus knows the identifier that resumes its conversation, and, for the clients of the wake daemon, when the
daemon of its machine asked for its kind of client in the last minute.
"""

from __future__ import annotations

import sqlite3
import threading
from dataclasses import asdict, dataclass

from . import address, presence, topics
from .clients import client_facts
from .session_state import REACHABLE_SECONDS, SessionState, load_metadata
from .user import USER

DAEMON_SECONDS = 60.0  # a wake daemon asks for work every few seconds


class Daemons:
    """When each machine last asked for work, for each kind of client. Kept in memory: known again within seconds."""

    def __init__(self) -> None:
        self._heard: dict[tuple[str, str], float] = {}
        self._lock = threading.Lock()

    def heard(self, hostname: str, client_type: str, now: float) -> None:
        with self._lock:
            self._heard[(hostname, client_type)] = now

    def alive(self, hostname: str, client_type: str, now: float) -> bool:
        with self._lock:
            return now - self._heard.get((hostname, client_type), float("-inf")) <= DAEMON_SECONDS


@dataclass(frozen=True)
class Recipient:
    key: str  # the session key: a short address could name another session later
    agent: str
    wake: str  # "yes", "maybe" (the extension of VS Code, if a window is open), or ""
    reason: str  # why it cannot be woken, or ""
    background: bool  # a wake-up runs the turn in a separate process

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


def recipients(
    conn: sqlite3.Connection, to: str, now: float, daemons: Daemons, reply_to: int | None = None
) -> list[Recipient]:
    """Return who a message of the user to `to` reaches, and whether each can be woken.

    Raise topics.UnknownTopic, address.UnknownAddress or address.SharedAddress as sending would.
    """
    group = to == "all" or to.startswith("#")
    if group:
        target = to if to == "all" else f"#{topics.require_topic(conn, to)}"
        found = topics.recipients(conn, target, topics.agent_key(conn, USER), now)
        keys = sorted(found, key=lambda key: found[key])
    else:
        keys = [topics.agent_key(conn, address.find_recipient(conn, to, now, reply_to))]
    signs = presence.read(conn, now)
    result = []
    for key in keys:
        rows = conn.execute(
            "SELECT * FROM agents WHERE session_key = ? ORDER BY last_seen, registered_at", (key,)
        ).fetchall()
        if rows:
            result.append(_recipient(rows, signs, group, daemons, now))
    return result


def _recipient(rows: list[sqlite3.Row], signs: presence.Signs, group: bool, daemons: Daemons, now: float) -> Recipient:
    row = rows[-1]
    state = signs.state(*rows)
    facts = client_facts(state.client)
    reason = _reason(state, row, group, daemons, now)
    wake = "" if reason else ("maybe" if facts.wake == "extension" else "yes")
    return Recipient(
        key=str(row["session_key"]),
        agent=str(row["agent_id"]),
        wake=wake,
        reason=reason,
        background=facts.in_background and not reason,
    )


def _reason(state: SessionState, row: sqlite3.Row, group: bool, daemons: Daemons, now: float) -> str:
    woken_by = client_facts(state.client).wake
    if not state.reachable or state.silent > REACHABLE_SECONDS:
        return "absent"
    if state.watching:
        return "watching"
    if not woken_by:
        return "client"
    if woken_by == "extension" and group:
        return "direct_only"
    if not state.wake:
        return "working"
    if woken_by != "service":
        return ""
    if not str(load_metadata(row["metadata"]).get("session_id") or "").strip():
        return "no_resume"
    return "" if daemons.alive(str(row["hostname"]), state.client, now) else "no_daemon"


def wakeable_keys(found: list[Recipient], announced: object) -> set[str]:
    """Return the session keys of `announced` that are still wakeable recipients. Anything else in it is ignored."""
    wanted = {key for key in announced if isinstance(key, str)} if isinstance(announced, list) else set()
    return {r.key for r in found if r.wake and r.key in wanted}
