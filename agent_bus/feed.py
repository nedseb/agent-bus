"""What the web page shows: messages, sessions, topics and waiting requests. Every function takes an open connection.

The page receives states that are already computed, and nothing that changes without anything to show: an identical
answer lets the server reply "not modified".
"""

from __future__ import annotations

import sqlite3
import time
from collections.abc import Iterable
from typing import Any

from . import topics, user_waits
from .requests import message_status

PAGE_SIZE = 200
RECENT_SECONDS = 86400.0  # a waiting request without activity for longer is shown apart
LISTED_SECONDS = 30 * 86400.0  # sessions never sign off: those not seen for longer are not listed
ONLINE_SECONDS = 900.0
_BASELINE = 0  # row of `user_seen` that says that the first sign-in was handled

Row = sqlite3.Row
_Request = tuple[Row, dict[str, Any]]  # a message and its status


def mark_existing_seen(conn: sqlite3.Connection, now: float) -> None:
    """Count what was sent before the first sign-in as seen. Later calls do nothing."""
    if conn.execute("INSERT OR IGNORE INTO user_seen (message_id, seen_at) VALUES (?, ?)", (_BASELINE, now)).rowcount:
        conn.execute("INSERT OR IGNORE INTO user_seen (message_id, seen_at) SELECT id, ? FROM messages", (now,))


def mark_seen(conn: sqlite3.Connection, message_ids: Iterable[int], now: float) -> None:
    conn.executemany(
        "INSERT OR IGNORE INTO user_seen (message_id, seen_at) SELECT id, ? FROM messages WHERE id = ?",
        [(now, message_id) for message_id in message_ids],
    )


def _last_activity(conn: sqlite3.Connection, row: Row) -> float:
    reply = conn.execute("SELECT MAX(created_at) AS at FROM messages WHERE reply_to = ?", (row["id"],)).fetchone()
    return max(float(row["created_at"]), float(reply["at"] or 0.0))


def _message(conn: sqlite3.Connection, row: Row, now: float, status: dict[str, Any] | None = None) -> dict[str, Any]:
    message = {
        "id": row["id"],
        "from": row["from_agent"],
        "to": row["to_agent"],
        "topic": row["topic"],
        "subject": row["subject"],
        "body": row["body"],
        "reply_to": row["reply_to"],
        "created_at": row["created_at"],
        "expects_reply": row["expects_reply"],
        "awaiting_user": row["awaiting_user"] == user_waits.WAITS,
        "seen": conn.execute("SELECT 1 FROM user_seen WHERE message_id = ?", (row["id"],)).fetchone() is not None,
        "status": status or message_status(conn, row),
    }
    if row["expects_reply"]:
        message["older"] = _last_activity(conn, row) < now - RECENT_SECONDS
    return message


def _is_waiting(status: dict[str, Any]) -> bool:
    return status["state"] not in ("answered", "closed")


def _recent_requests(conn: sqlite3.Connection, now: float) -> list[_Request]:
    """Waiting requests with some activity in the last day."""
    rows = conn.execute(
        """
        SELECT * FROM messages WHERE expects_reply != '' AND closed_at IS NULL AND (
            created_at >= :since OR id IN (SELECT reply_to FROM messages WHERE created_at >= :since AND reply_to > 0)
        ) ORDER BY id
        """,
        {"since": now - RECENT_SECONDS},
    ).fetchall()
    found = ((row, message_status(conn, row)) for row in rows)
    return [(row, status) for row, status in found if _is_waiting(status)]


def _abandoned_requests(conn: sqlite3.Connection, now: float) -> list[_Request]:
    """The last waiting requests without activity for a day, oldest first."""
    found: list[_Request] = []
    rows = conn.execute(
        """
        SELECT * FROM messages m WHERE expects_reply != '' AND closed_at IS NULL AND created_at < :since
          AND NOT EXISTS (SELECT 1 FROM messages r WHERE r.reply_to = m.id AND r.created_at >= :since)
        ORDER BY id DESC
        """,
        {"since": now - RECENT_SECONDS},
    )
    for row in rows:
        status = message_status(conn, row)
        if _is_waiting(status):
            found.append((row, status))
            if len(found) == PAGE_SIZE:
                break
    return found[::-1]


def _waiting_view(conn: sqlite3.Connection, recent: list[_Request], now: float) -> list[dict[str, Any]]:
    requests = recent + _abandoned_requests(conn, now)
    messages = [_message(conn, row, now, status) for row, status in requests]
    for row, _ in requests:
        replies = conn.execute("SELECT * FROM messages WHERE reply_to = ?", (row["id"],)).fetchall()
        messages += [_message(conn, reply, now) for reply in replies]
    # A reply can itself be a waiting request
    return sorted({m["id"]: m for m in messages}.values(), key=lambda m: int(m["id"]))


def page(conn: sqlite3.Connection, topic: str, before: int | None, now: float) -> dict[str, Any]:
    """Return the last messages of a topic (or of all if empty), or those that precede the message `before`."""
    where, params = [], {"topic": topic, "before": before, "limit": PAGE_SIZE + 1}
    if topic:
        where.append("topic = :topic")
    if before is not None:
        where.append("id < :before")
    rows = conn.execute(
        f"SELECT * FROM messages {'WHERE ' + ' AND '.join(where) if where else ''} ORDER BY id DESC LIMIT :limit",
        params,
    ).fetchall()
    return {
        "messages": [_message(conn, row, now) for row in reversed(rows[:PAGE_SIZE])],
        "has_older": len(rows) > PAGE_SIZE,
    }


def by_number(conn: sqlite3.Connection, message_ids: list[int], now: float) -> dict[str, Any]:
    marks = ",".join("?" * len(message_ids))
    rows = conn.execute(f"SELECT * FROM messages WHERE id IN ({marks}) ORDER BY id", message_ids).fetchall()
    return {"messages": [_message(conn, row, now) for row in rows], "has_older": False}


def _session_state(row: Row, now: float) -> str:
    if now - float(row["last_seen"]) > ONLINE_SECONDS:
        return "offline"
    if row["status"] == "busy":
        return "working"
    return "watching" if topics.is_watching(topics.load_metadata(row["metadata"]), now) else "idle"


def _sessions(conn: sqlite3.Connection, now: float) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Return every known name, and the recent sessions under the last name each used."""
    rows = conn.execute("SELECT * FROM agents ORDER BY last_seen, registered_at").fetchall()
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
    current = {row["session_key"]: row for row in rows if float(row["last_seen"]) >= now - LISTED_SECONDS}
    sessions = [
        {
            "id": row["agent_id"],
            "state": _session_state(row, now),
            "topics": topics.member_topics(conn, key),
        }
        for key, row in current.items()
    ]
    return dict(sorted(names.items())), sorted(sessions, key=lambda s: str(s["id"]))


def state(conn: sqlite3.Connection, view: str, topic: str) -> dict[str, Any]:
    """Return everything the page shows for a view: 'all', 'topic' or 'waiting'."""
    now = time.time()
    unseen = {
        row["topic"]: row["n"]
        for row in conn.execute(
            """
            SELECT topic, COUNT(*) AS n FROM messages m
            WHERE NOT EXISTS (SELECT 1 FROM user_seen s WHERE s.message_id = m.id) GROUP BY topic
            """
        )
    }
    recent = _recent_requests(conn, now)
    agents, sessions = _sessions(conn, now)
    waits = user_waits.shown(conn, now)
    content = (
        {"messages": _waiting_view(conn, recent, now), "has_older": False}
        if view == "waiting"
        else page(conn, topic, None, now)
    )
    return {
        "agents": agents,
        "sessions": sessions,
        "topics": [{"name": t["name"], "unseen": unseen.get(t["name"], 0)} for t in topics.list_topics(conn, now)],
        "unseen": sum(unseen.values()),
        "waiting": {
            "count": len(recent) + sum(not wait["older"] for wait in waits),
            "approvals": [
                {"request": row["id"], "reply": recipient["reply_id"], "agent": recipient["agent_id"]}
                for row, status in recent
                for recipient in status["recipients"]
                if recipient["reply"] == "needs_user"
            ],
            "waits": waits,
        },
        **content,
    }
