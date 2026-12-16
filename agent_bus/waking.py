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

from . import address, lifetime, presence, topics
from .clients import client_facts
from .session_state import REACHABLE_SECONDS, SessionState, load_metadata
from .user import USER

DAEMON_SECONDS = 60.0  # a wake daemon asks for work every few seconds

# Why a session cannot be woken: the page has a text for each
REASONS = ("absent", "watching", "client", "direct_only", "working", "no_resume", "no_daemon", "no_reminder_wake")


class Daemons:
    """When each machine last asked for work, for each kind of client. Kept in memory: known again within seconds."""

    def __init__(self) -> None:
        # (hostname, client_type, handles reminders) -> last request for work
        self._heard: dict[tuple[str, str, bool], float] = {}
        self._lock = threading.Lock()

    def heard(self, hostname: str, client_type: str, now: float, reminders: bool = False) -> None:
        """Note a request for work. `reminders` says that the daemon handles reminders."""
        with self._lock:
            self._heard[(hostname, client_type, reminders)] = now

    def alive(self, hostname: str, client_type: str, now: float, reminders: bool = False) -> bool:
        """Whether a daemon asked for this kind of client in the last minute, one that handles reminders if asked.

        Two daemons of different versions on one machine are both remembered.
        """
        with self._lock:
            kinds = (True,) if reminders else (True, False)
            last = max(self._heard.get((hostname, client_type, kind), float("-inf")) for kind in kinds)
        return now - last <= DAEMON_SECONDS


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
        target = to if to == "all" else f"#{topics.require_topic(conn, to, now)}"
        keys = list(topics.recipients(conn, target, topics.agent_key(conn, USER), now))
    else:
        keys = [topics.agent_key(conn, address.find_recipient(conn, to, now, reply_to))]
    return describe(conn, keys, group, now, daemons)


def for_reminder(conn: sqlite3.Connection, message_id: int, now: float, daemons: Daemons) -> list[Recipient]:
    """Return the sessions that a reminder of a question of the user concerns, and whether each can be woken for it.

    Raise lifetime.NotRemindable when the question cannot be reminded.
    """
    message = lifetime.remindable(conn, message_id, now)
    return describe(conn, lifetime.concerned(conn, message, now), not message["to_key"], now, daemons, reminder=True)


def describe(
    conn: sqlite3.Connection, keys: list[str], group: bool, now: float, daemons: Daemons, reminder: bool = False
) -> list[Recipient]:
    """Say of each session whether it can be woken now, for a message to a group or to it, or for a reminder."""
    signs = presence.read(conn, now)
    result = []
    for key in keys:
        rows = conn.execute(
            "SELECT * FROM agents WHERE session_key = ? ORDER BY last_seen, registered_at", (key,)
        ).fetchall()
        if rows:
            result.append(_recipient(rows, signs, group, daemons, now, reminder))
    return sorted(result, key=lambda r: r.agent)


def _recipient(
    rows: list[sqlite3.Row], signs: presence.Signs, group: bool, daemons: Daemons, now: float, reminder: bool
) -> Recipient:
    row = rows[-1]
    state = signs.state(*rows)
    facts = client_facts(state.client)
    reason = _reason(state, row, group, daemons, now, reminder)
    wake = "" if reason else ("maybe" if facts.wake == "extension" else "yes")
    return Recipient(
        key=str(row["session_key"]),
        agent=str(row["agent_id"]),
        wake=wake,
        reason=reason,
        background=facts.in_background and not reason,
    )


def _reason(state: SessionState, row: sqlite3.Row, group: bool, daemons: Daemons, now: float, reminder: bool) -> str:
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
        # The extension wakes once for a message number: it would ignore a reminder
        return "no_reminder_wake" if reminder else ""
    if not str(load_metadata(row["metadata"]).get("session_id") or "").strip():
        return "no_resume"
    hostname = str(row["hostname"])
    if not daemons.alive(hostname, state.client, now):
        return "no_daemon"
    return "" if not reminder or daemons.alive(hostname, state.client, now, reminders=True) else "no_reminder_wake"


def wakeable_keys(found: list[Recipient], announced: object) -> set[str]:
    """Return the session keys of `announced` that are still wakeable recipients. Anything else in it is ignored."""
    wanted = {key for key in announced if isinstance(key, str)} if isinstance(announced, list) else set()
    return {r.key for r in found if r.wake and r.key in wanted}
