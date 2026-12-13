"""What the web page shows: conversations, sessions, topics and what waits for the user. Every function takes an open connection.

The page receives states that are already computed, and nothing that changes without anything to show: an identical
answer lets the server reply "not modified".
"""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Iterable, Mapping
from typing import Any

from . import conversations, topics, user_waits
from .conversations import Conversation
from .requests import RECENT_SECONDS, message_status
from .user import USER

FINISHED = 50  # conversations where nothing is expected, until the user asks for more
LISTED_SECONDS = 30 * 86400.0  # sessions never sign off: those not seen for longer are not listed
ONLINE_SECONDS = 900.0
_BASELINE = 0  # row of `user_seen` that says that the first sign-in was handled

Row = sqlite3.Row
View = tuple[str, str]  # 'all', 'topic', 'session' or 'conversation', and which one


def mark_existing_seen(conn: sqlite3.Connection, now: float) -> None:
    """Count what agents said to each other before the first sign-in as seen. Later calls do nothing."""
    if conn.execute("INSERT OR IGNORE INTO user_seen (message_id, seen_at) VALUES (?, ?)", (_BASELINE, now)).rowcount:
        conn.execute(
            "INSERT OR IGNORE INTO user_seen (message_id, seen_at) SELECT id, ? FROM messages WHERE to_agent != ?",
            (now, USER),
        )


def mark_seen(conn: sqlite3.Connection, view: View, last: int, now: float) -> None:
    """Count every message of a view as seen, up to the last one that the page received.

    An agent that wrote to the user then knows that they read it.
    """
    _, _, aliases = _sessions(conn, now)
    shown = conversations.in_view(conn, conversations.every(conn, now), *view, aliases)
    new = [m for c in shown for m in c.messages if not m["seen"] and m["id"] <= last]
    conn.executemany(
        "INSERT OR IGNORE INTO user_seen (message_id, seen_at) VALUES (?, ?)", [(m["id"], now) for m in new]
    )
    conn.executemany(
        "INSERT OR IGNORE INTO message_reads (message_id, agent_id, read_at, session_key) VALUES (?, ?, ?, ?)",
        [(m["id"], USER, now, USER) for m in new if m["to_agent"] == USER],
    )


def _messages(conn: sqlite3.Connection, conversation: Conversation) -> list[dict[str, Any]]:
    found = []
    for known in conversation.messages:
        row = conn.execute("SELECT * FROM messages WHERE id = ?", (known["id"],)).fetchone()
        found.append(
            {
                "id": row["id"],
                "from": row["from_agent"],
                "to": row["to_agent"],
                "subject": row["subject"],
                "body": row["body"],
                "created_at": row["created_at"],
                "expects_reply": row["expects_reply"],
                "awaiting_user": row["awaiting_user"] == user_waits.WAITS,
                "seen": bool(known["seen"]),
                "status": message_status(conn, row),
            }
        )
    return found


def _session_state(row: Row, now: float) -> str:
    if now - float(row["last_seen"]) > ONLINE_SECONDS:
        return "offline"
    if row["status"] == "busy":
        return "working"
    return "watching" if topics.is_watching(topics.load_metadata(row["metadata"]), now) else "idle"


def _twins(rows: Iterable[Row]) -> dict[str, str]:
    """Return the sessions that also appear under the plain name of their client, because their hooks do not run.

    Only one session of this client may be known in this folder, and seen at most a day apart: otherwise nothing says
    which one it is.
    """
    places: dict[tuple[str, str, str], set[str]] = {}
    plain = {}
    seen: dict[str, float] = {}
    for row in rows:
        place = (row["client_type"], row["hostname"], row["repo"])
        seen[row["session_key"]] = max(float(row["last_seen"]), seen.get(row["session_key"], 0.0))
        if row["session_key"] != row["agent_id"]:
            places.setdefault(place, set()).add(row["session_key"])
        elif _is_plain(row) and row["repo"]:
            plain[str(row["session_key"])] = place
    twins = {key: next(iter(places[place])) for key, place in plain.items() if len(places.get(place, ())) == 1}
    return {key: twin for key, twin in twins.items() if abs(seen[key] - seen[twin]) < RECENT_SECONDS}


def _is_plain(row: Row) -> bool:
    return bool(row["agent_id"] == f"{row['client_type']}@{row['hostname']}")


def _sessions(conn: sqlite3.Connection, now: float) -> tuple[dict[str, Any], dict[str, list[Row]], dict[str, str]]:
    """Return every known name, the names of each recent session (the last used at the end), and the sessions that
    appear twice."""
    rows = conn.execute("SELECT * FROM agents ORDER BY last_seen, registered_at").fetchall()
    recent = [row for row in rows if float(row["last_seen"]) >= now - LISTED_SECONDS]
    aliases = _twins(recent)
    titles = {row["session_key"]: row["title"] for row in conn.execute("SELECT * FROM session_titles")}
    since: dict[str, float] = {}  # when the bus first saw each session
    for row in rows:
        key = row["session_key"]
        since[key] = min(float(row["registered_at"]), since.get(key, now))
    names = {
        row["agent_id"]: {
            "session": row["session_key"],
            "client": row["client_type"],
            "machine": row["hostname"],
            "folder": row["repo"],
            "task": row["task"],
            "title": titles.get(row["session_key"], ""),
            "since": since[row["session_key"]],
            "identified": not (_is_plain(row) and row["session_key"] == row["agent_id"]),
        }
        for row in rows
    }
    sessions: dict[str, list[Row]] = {}
    for row in recent:
        sessions.setdefault(row["session_key"], []).append(row)
    for other, key in aliases.items():
        names[other] = names[sessions[key][-1]["agent_id"]]
        sessions[key][:0] = sessions.pop(other)
    return dict(sorted(names.items())), sessions, aliases


_STATES = ("working", "watching", "idle", "offline")


def _session(conn: sqlite3.Connection, key: str, names: list[Row], last: dict[str, Any] | None, now: float) -> Any:
    state = min((_session_state(row, now) for row in names), key=_STATES.index)
    seen = max(float(row["last_seen"]) for row in names)
    return {
        "id": names[-1]["agent_id"],
        "state": state,
        "topics": topics.member_topics(conn, key),
        "last": last,
        "reachable": now - seen <= topics.ACTIVE_SECONDS,  # by a message to a group
        "wake": topics.wake_kind(names[-1], now),
        # A session at work, or its watcher, calls all the time: this would change without anything to show
        "last_seen": seen // 60 * 60 if state in ("idle", "offline") else None,
    }


def _last_messages(
    conn: sqlite3.Connection, found: Iterable[Conversation], aliases: Mapping[str, str]
) -> dict[str, dict[str, Any]]:
    """Return the last message that each session wrote."""
    last: dict[str, tuple[Row, int]] = {}
    for conversation in found:
        for message in conversation.messages:
            key = aliases.get(message["from_key"], message["from_key"])
            if key not in last or last[key][0]["id"] < message["id"]:
                last[key] = (message, conversation.id)
    return {
        key: {"title": conversations.message_title(conn, row), "conversation": number, "at": row["created_at"]}
        for key, (row, number) in last.items()
    }


def _context(
    conn: sqlite3.Connection, found: list[Conversation], session: str, aliases: Mapping[str, str]
) -> dict[str, Any]:
    """Return what helps the user to understand the question of a session: its topics and its last conversations."""
    latest = sorted(
        conversations.in_view(conn, found, "session", session, aliases), key=lambda c: (c.at, c.id), reverse=True
    )
    return {
        "topics": topics.member_topics(conn, session),
        "conversations": [
            {"id": c.id, "title": conversations.message_title(conn, c.messages[0]), "at": c.at} for c in latest[:5]
        ],
    }


def _messages_to_user(found: Iterable[Conversation]) -> list[dict[str, Any]]:
    """Return the questions that the user has not answered, and the other messages that they have not seen."""
    messages = []
    for conversation in found:
        questions = [q["message"] for q in conversation.questions()]
        approvals = [a["reply"] for a in conversation.approvals()]  # already said to wait for the user
        messages += [
            {
                "message": m["id"],
                "agent": m["from_agent"],
                "at": m["created_at"],
                "conversation": conversation.id,
                "question": m["id"] in questions,
            }
            for m in conversation.messages
            if m["to_agent"] == USER and m["id"] not in approvals and (m["id"] in questions or not m["seen"])
        ]
    return messages


def state(conn: sqlite3.Connection, view: View, opened: int | None, limit: int) -> dict[str, Any]:
    """Return everything the page shows: the conversations of a view, and the messages of the `opened` one.

    Finished conversations are limited in number; those where something is expected are all there.
    """
    now = time.time()
    agents, sessions, aliases = _sessions(conn, now)
    found = conversations.every(conn, now)
    waits = [wait | _context(conn, found, wait["session"], aliases) for wait in user_waits.shown(conn, now)]
    waiting = [c for c in found if c.awaited_since() is not None]

    def marks(topic: str | None) -> dict[str, Any]:
        """Return the marks of the tab of a topic, or of the one that shows everything."""
        return {
            "unseen": sum(c.unseen for c in found if topic in (None, c.topic)),
            "waiting": any(topic in (None, c.topic) for c in waiting)
            or any(topic is None or topic in wait["topics"] for wait in waits if not wait["older"]),
        }

    groups: dict[str, list[Conversation]] = {"approval": [], "running": [], "recent": [], "older": []}
    for conversation in sorted(
        conversations.in_view(conn, found, *view, aliases), key=lambda c: (c.at, c.id), reverse=True
    ):
        groups[conversation.group(now)].append(conversation)
    groups["approval"].sort(key=lambda c: c.awaited_since() or 0.0)
    more = len(groups["recent"]) > limit
    # An old request without an answer is always sent, even when its conversation went on without it
    groups["recent"] = [c for i, c in enumerate(groups["recent"]) if i < limit or c.abandoned]
    selected = conversations.in_view(conn, found, "conversation", str(opened), aliases) if opened is not None else []
    last = _last_messages(conn, found, aliases)
    return {
        "agents": agents,
        "sessions": sorted(
            (_session(conn, key, names, last.get(key), now) for key, names in sessions.items()),
            key=lambda s: str(s["id"]),
        ),
        "topics": [{"name": t["name"]} | marks(t["name"]) for t in topics.list_topics(conn, now)],
        **marks(None),
        "awaited": {
            "approvals": [a | {"conversation": c.id} for c in waiting for a in c.approvals()],
            "waits": waits,
            "messages": _messages_to_user(found),
        },
        "conversations": [conversations.summary(conn, c, now) for group in groups.values() for c in group],
        "more": more,
        "open": conversations.summary(conn, selected[0], now) | {"messages": _messages(conn, selected[0])}
        if selected
        else None,
        "last": max((c.messages[-1]["id"] for c in found), default=0),
    }
