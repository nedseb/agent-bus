"""How long conversations live: active, then archived, then erased.

A conversation is active until a day after its last message, and while it waits for the user. Only then are its messages
delivered. Nothing changes this state: it is computed from dates at each reading. Every function takes an open connection.
"""

from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager

from . import presence, user_waits
from .requests import is_waiting, message_status
from .user import USER

ARCHIVED_AFTER = 86400.0
DAY = 86400.0

# The message `m` belongs to an active conversation, and was not sent before the reply that opened it again.
# `:active` comes from `active_list`.
DELIVERED = """(m.conversation IN (SELECT value FROM json_each(:active))
    AND m.id >= (SELECT reopened_by FROM conversations c WHERE c.id = m.conversation))"""


class Erased(ValueError):
    def __init__(self, message_id: int) -> None:
        super().__init__(
            f"The conversation of message #{message_id} was erased, because nobody wrote in it for a long time. "
            "Start a new one, without reply_to."
        )


def approvals(conn: sqlite3.Connection) -> set[tuple[int, str]]:
    """Return the conversations where a reply waits for an approval of the user, each with the session that waits."""
    rows = conn.execute(
        """
        SELECT q.*, r.id AS reply, r.from_key AS waiting FROM messages r JOIN messages q ON q.id = r.reply_to
        WHERE r.awaiting_user = ? AND q.expects_reply != '' AND q.closed_at IS NULL
        """,
        (user_waits.WAITS,),
    ).fetchall()
    found = set()
    for row in rows:
        status = message_status(conn, row)
        # A later reply of the same session may have replaced this one
        if is_waiting(status) and any(r["reply_id"] == row["reply"] for r in status["recipients"]):
            found.add((int(row["conversation"]), str(row["waiting"])))
    return found


def _waiting(conn: sqlite3.Connection) -> set[tuple[int, str]]:
    """Return the conversations that wait for the user, each with the session that waits."""
    questions = conn.execute(
        "SELECT * FROM messages WHERE to_agent = ? AND expects_reply != '' AND closed_at IS NULL", (USER,)
    ).fetchall()
    # What was already archived when the session began to wait has nothing to do with it
    blocked = conn.execute(
        """
        SELECT DISTINCT c.id, w.session_key
        FROM user_waits w
        JOIN messages m ON m.from_key = w.session_key OR m.to_key = w.session_key OR (
            m.expects_reply != ''  -- an announcement to a group asks nothing
            AND m.id IN (SELECT message_id FROM message_recipients WHERE session_key = w.session_key)
        )
        JOIN conversations c ON c.id = m.conversation
        WHERE MAX(c.last_at, c.answered_at) >= w.created_at - ?
        """,
        (ARCHIVED_AFTER,),
    ).fetchall()
    return (
        approvals(conn)
        | {(int(q["conversation"]), str(q["from_key"])) for q in questions if is_waiting(message_status(conn, q))}
        | {(int(row["id"]), str(row["session_key"])) for row in blocked}
    )


def active(conn: sqlite3.Connection, now: float) -> set[int]:
    """Return the conversations that are not archived."""
    recent = conn.execute(
        "SELECT id FROM conversations WHERE MAX(last_at, answered_at) >= ?", (now - ARCHIVED_AFTER,)
    ).fetchall()
    return {int(row["id"]) for row in recent} | {number for number, _ in _waiting(conn)}


def active_list(conn: sqlite3.Connection, now: float) -> str:
    """Return `active` as the parameter `:active` of `DELIVERED`."""
    return json.dumps(sorted(active(conn, now)))


@contextmanager
def answer_of_user(conn: sqlite3.Connection, session_key: str, now: float) -> Iterator[None]:
    """Give a day to the conversations that a session stops blocking in this block: it can now go on.

    Without it, the answer to a question of Friday would archive on Monday what the session needs to continue.
    """
    before = {number for number, key in _waiting(conn) if key == session_key}
    yield
    if before:
        ended = before - {number for number, key in _waiting(conn) if key == session_key}
        conn.executemany("UPDATE conversations SET answered_at = ? WHERE id = ?", [(now, number) for number in ended])


def conversation_of(conn: sqlite3.Connection, message_id: int | None) -> int | None:
    """Return the conversation of a message, or None if this number was never given; raise Erased if it was."""
    if message_id is None:
        return None
    row = conn.execute("SELECT conversation FROM messages WHERE id = ?", (message_id,)).fetchone()
    if row:
        return int(row["conversation"])
    last = conn.execute("SELECT seq FROM sqlite_sequence WHERE name = 'messages'").fetchone()
    if last and 0 < message_id <= last["seq"]:
        raise Erased(message_id)
    return None


def add(conn: sqlite3.Connection, message_id: int, conversation: int | None, now: float) -> None:
    """File a new message in its conversation, or in a new one. A reply opens an archived conversation again."""
    if conversation is None:
        conversation = message_id
        conn.execute("INSERT INTO conversations (id, last_at) VALUES (?, ?)", (conversation, now))
    elif conversation not in active(conn, now):
        conn.execute("UPDATE conversations SET reopened_by = ? WHERE id = ?", (message_id, conversation))
    conn.execute("UPDATE conversations SET last_at = ? WHERE id = ?", (now, conversation))
    conn.execute("UPDATE messages SET conversation = ? WHERE id = ?", (conversation, message_id))


def earlier(conn: sqlite3.Connection, message: sqlite3.Row) -> int:
    """Return how many messages come before the one that opened its conversation again; 0 for any other message."""
    row = conn.execute(
        """
        SELECT COUNT(*) AS number FROM messages m JOIN conversations c ON c.id = m.conversation
        WHERE c.id = ? AND c.reopened_by = ? AND m.id < c.reopened_by
        """,
        (message["conversation"], message["id"]),
    ).fetchone()
    return int(row["number"])


def file_existing(conn: sqlite3.Connection, now: float) -> None:
    """Give a conversation to the messages that have none: those of the versions before conversations had an end."""
    rows = conn.execute("SELECT id, reply_to, created_at FROM messages WHERE conversation = 0 ORDER BY id").fetchall()
    for row in rows:
        parent = conn.execute("SELECT conversation FROM messages WHERE id = ?", (row["reply_to"],)).fetchone()
        number = parent["conversation"] if parent and parent["conversation"] else row["id"]
        conn.execute("UPDATE messages SET conversation = ? WHERE id = ?", (number, row["id"]))
        conn.execute(
            """
            INSERT INTO conversations (id, last_at) VALUES (?, ?)
            ON CONFLICT(id) DO UPDATE SET last_at = MAX(last_at, excluded.last_at)
            """,
            (number, row["created_at"]),
        )
    if rows:  # their senders are not told now of what happened long ago
        conn.execute(
            "UPDATE messages SET told = 1 WHERE conversation NOT IN (SELECT value FROM json_each(?))",
            (active_list(conn, now),),
        )


def erase(conn: sqlite3.Connection, days: float, now: float) -> None:
    """Erase the conversations and the sessions without any activity for `days`, or nothing if it is 0."""
    presence.forget(conn, now)
    if days <= 0:
        return
    before = now - days * DAY
    ended = "SELECT id FROM conversations WHERE MAX(last_at, answered_at) < ?"
    old = f"SELECT id FROM messages WHERE conversation IN ({ended})"
    for table in ("user_seen", "message_reads", "message_recipients"):
        conn.execute(f"DELETE FROM {table} WHERE message_id IN ({old})", (before,))
    conn.execute(f"DELETE FROM messages WHERE id IN ({old})", (before,))
    conn.execute(f"DELETE FROM conversations WHERE id IN ({ended})", (before,))
    conn.execute("DELETE FROM wake_notes WHERE created_at < ?", (before,))  # they quote messages
    conn.execute("DELETE FROM user_waits WHERE created_at < ?", (before,))

    # The conversations that remain still name their sessions, and a reply can be for them
    gone = """SELECT session_key FROM agents GROUP BY session_key HAVING MAX(last_seen) < ?
        AND session_key NOT IN (SELECT from_key FROM messages UNION SELECT to_key FROM messages)
        AND session_key NOT IN (SELECT value FROM json_each(?))"""
    names = f"SELECT agent_id FROM agents WHERE session_key IN ({gone})"
    values = (before, json.dumps(sorted(presence.read(conn, now).open_sessions)))
    conn.execute(f"DELETE FROM wake_notes WHERE agent_id IN ({names})", values)
    for table in ("session_titles", "topic_members", "user_waits", "missed_notices", "agents"):
        conn.execute(f"DELETE FROM {table} WHERE session_key IN ({gone})", values)


def date(at: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(at))
