"""What the web page shows: conversations, sessions, topics and what waits for the user. Every function takes an open connection.

The page receives states that are already computed, and nothing that changes without anything to show: an identical
answer lets the server reply "not modified".
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable
from typing import Any

from . import conversations, lifetime, presence, topics, user_waits
from .conversations import Conversation
from .user import USER

FINISHED = 50  # conversations where nothing is expected, until the user asks for more
LISTED_SECONDS = 30 * 86400.0  # sessions never sign off: those not seen for longer are not listed
_BASELINE = 0  # row of `user_seen` that says that the first sign-in was handled

Row = sqlite3.Row
View = tuple[str, str]  # as `conversations.in_view` reads it


def mark_existing_seen(conn: sqlite3.Connection, now: float) -> None:
    """Count what agents said to each other before the first sign-in as seen. Later calls do nothing."""
    if conn.execute("INSERT OR IGNORE INTO user_seen (message_id, seen_at) VALUES (?, ?)", (_BASELINE, now)).rowcount:
        conn.execute(
            "INSERT OR IGNORE INTO user_seen (message_id, seen_at) SELECT id, ? FROM messages WHERE to_agent != ?",
            (now, USER),
        )


def mark_seen(conn: sqlite3.Connection, view: View, last: int, now: float, archived: bool = True) -> None:
    """Count every message of a view as seen, up to the last one that the page received.

    Without `archived`, the page hides the archived conversations: the user has not seen them. An agent that wrote to the user then knows that they read it.
    """
    shown = [
        c for c in conversations.in_view(conn, conversations.every(conn, now), *view) if archived or not c.archived
    ]
    new = [m for c in shown for m in c.messages if not m["seen"] and m["id"] <= last]
    conn.executemany(
        "INSERT OR IGNORE INTO user_seen (message_id, seen_at) VALUES (?, ?)", [(m["id"], now) for m in new]
    )
    conn.executemany(
        "INSERT OR IGNORE INTO message_reads (message_id, agent_id, read_at, session_key) VALUES (?, ?, ?, ?)",
        [(m["id"], USER, now, USER) for m in new if m["to_agent"] == USER],
    )


def _messages(reading: lifetime.Reading, conversation: Conversation) -> list[dict[str, Any]]:
    conn = reading.conn
    found = []
    for known in conversation.messages:
        row = conn.execute("SELECT * FROM messages WHERE id = ?", (known["id"],)).fetchone()
        status = reading.status(row)
        request_to_group = row["expects_reply"] and (row["to_agent"] == "all" or row["to_agent"].startswith("#"))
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
                "status": status
                | {"recipients": [r | {"reading": lifetime.reading_key(row, status, r)} for r in status["recipients"]]},
                "settleable": lifetime.settleable(row, status, conversation.archived),
                # Nobody read it, and the bus no longer delivers it. The user reads theirs here
                "undelivered": not reading.delivered(row) and status["read"] == 0 and row["to_agent"] != USER,
                **({"absent": topics.absent_of(conn, row["id"])} if request_to_group else {}),
            }
        )
    return found


def _sessions(conn: sqlite3.Connection, now: float) -> tuple[dict[str, Any], dict[str, list[Row]]]:
    """Return every known name, and the names of each recent session (the last used at the end)."""
    rows = conn.execute("SELECT * FROM agents ORDER BY last_seen, registered_at").fetchall()
    still_open = presence.read(conn, now).open_sessions
    recent = [
        row for row in rows if float(row["last_seen"]) >= now - LISTED_SECONDS or row["session_key"] in still_open
    ]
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
        }
        for row in rows
    }
    sessions: dict[str, list[Row]] = {}
    for row in recent:
        sessions.setdefault(row["session_key"], []).append(row)
    return dict(sorted(names.items())), sessions


def _session(
    conn: sqlite3.Connection, key: str, names: list[Row], last: dict[str, Any] | None, signs: presence.Signs
) -> Any:
    state = signs.state(*names)
    seen = max(float(row["last_seen"]) for row in names)
    return {
        "id": names[-1]["agent_id"],
        "state": state.activity,
        "topics": topics.member_topics(conn, key),
        "choices": topics.user_choices(conn, key),  # where the user placed the session or removed it
        "last": last,
        "reachable": state.reachable,  # not absent
        "in_use": state.in_use,  # listed among the sessions in use, not in the offline group
        "wake": state.wake,
        # A session at work, or its watcher, calls all the time: this would change without anything to show
        "last_seen": seen // 60 * 60 if state.activity not in ("working", "watching") else None,
    }


def _last_messages(conn: sqlite3.Connection, found: Iterable[Conversation]) -> dict[str, dict[str, Any]]:
    """Return the last message that each session wrote."""
    last: dict[str, tuple[Row, int]] = {}
    for conversation in found:
        for message in conversation.messages:
            key = message["from_key"]
            if key not in last or last[key][0]["id"] < message["id"]:
                last[key] = (message, conversation.id)
    return {
        key: {"title": conversations.message_title(conn, row), "conversation": number, "at": row["created_at"]}
        for key, (row, number) in last.items()
    }


def _context(conn: sqlite3.Connection, found: list[Conversation], session: str) -> dict[str, Any]:
    """Return what helps the user to understand the question of a session: its topics and its last conversations."""
    its_own = conversations.of_session(conn, found, session, announcements=False)
    latest = sorted(its_own, key=lambda c: (c.at, c.id), reverse=True)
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


def state(
    conn: sqlite3.Connection, view: View, opened: int | None, limit: int, now: float, archived: bool = True
) -> dict[str, Any]:
    """Return everything the page shows: the conversations of a view, and the messages of the `opened` one.

    Finished conversations are limited in number; those where something is expected are all there.
    Without `archived`, the archived conversations are only counted.
    """
    agents, sessions = _sessions(conn, now)
    reading = lifetime.Reading(conn, now)
    found = conversations.every(conn, now, reading)
    signs = presence.read(conn, now)
    waits = [wait | _context(conn, found, wait["session"]) for wait in user_waits.shown(conn)]
    waiting = [c for c in found if c.awaited_since() is not None]

    def marks(topic: str | None) -> dict[str, Any]:
        """Return the marks of the tab of a topic, or of the one that shows everything."""
        return {
            "unseen": sum(c.unseen for c in found if topic in (None, c.topic) and (archived or not c.archived)),
            "waiting": any(topic in (None, c.topic) for c in waiting)
            or any(topic is None or topic in wait["topics"] for wait in waits),
        }

    groups: dict[str, list[Conversation]] = {"approval": [], "running": [], "recent": []}
    shown = conversations.in_view(conn, found, *view)
    for conversation in sorted(shown, key=lambda c: (c.at, c.id), reverse=True):
        if archived or not conversation.archived:
            groups[conversation.group()].append(conversation)
    groups["approval"].sort(key=lambda c: c.awaited_since() or 0.0)
    more = len(groups["recent"]) > limit
    groups["recent"] = groups["recent"][:limit]
    selected = conversations.in_view(conn, found, "conversation", str(opened)) if opened is not None else []
    last = _last_messages(conn, found)
    return {
        "agents": agents,
        "sessions": sorted(
            (_session(conn, key, names, last.get(key), signs) for key, names in sessions.items()),
            key=lambda s: str(s["id"]),
        ),
        "topics": [{"name": t["name"]} | marks(t["name"]) for t in topics.list_topics(conn, now)],
        **marks(None),
        "awaited": {
            "approvals": [a | {"conversation": c.id} for c in waiting for a in c.approvals()],
            "waits": waits,
            "messages": _messages_to_user(found),
        },
        "conversations": [conversations.summary(conn, c) for group in groups.values() for c in group],
        "more": more,
        "archived": sum(c.archived for c in shown),
        "open": conversations.summary(conn, selected[0]) | {"messages": _messages(reading, selected[0])}
        if selected
        else None,
        "last": max((c.messages[-1]["id"] for c in found), default=0),
    }
