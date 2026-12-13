"""State of a message: who has read it, who has answered, and what is still expected."""

from __future__ import annotations

import sqlite3
from typing import Any

from .topics import agent_key

EXPECTS = ("", "one", "everyone")  # nobody has to reply, one reply is enough, every recipient must reply


def _recipient_status(conn: sqlite3.Connection, message_id: int, session_key: str, agent_id: str) -> dict[str, Any]:
    params = {"message": message_id, "key": session_key, "agent": agent_id}
    # A session may have read or answered under another of its names
    names = "(SELECT agent_id FROM agents WHERE session_key = :key UNION SELECT :agent)"
    last_reply = conn.execute(
        f"SELECT awaiting_user FROM messages WHERE reply_to = :message AND from_agent IN {names} ORDER BY id DESC LIMIT 1",
        params,
    ).fetchone()
    read = conn.execute(
        f"SELECT 1 FROM message_reads WHERE message_id = :message AND state = 'read' AND agent_id IN {names} LIMIT 1",
        params,
    ).fetchone()
    reply = "" if last_reply is None else "needs_user" if last_reply["awaiting_user"] else "answered"
    return {"agent_id": agent_id, "read": read is not None or bool(reply), "reply": reply}


def message_status(conn: sqlite3.Connection, message: sqlite3.Row) -> dict[str, Any]:
    """Return the state of a message and of each of its recipients.

    `state` is read or unread for a piece of information; unread, waiting, needs_user, answered or
    closed for a request.
    """
    target = message["to_agent"]
    if target == "all" or target.startswith("#"):
        rows = conn.execute(
            "SELECT session_key, agent_id FROM message_recipients WHERE message_id = ? ORDER BY agent_id",
            (message["id"],),
        ).fetchall()
        sessions = [(r["session_key"], r["agent_id"]) for r in rows]
    else:
        sessions = [(agent_key(conn, target), target)]
    recipients = [_recipient_status(conn, message["id"], key, name) for key, name in sessions]
    total = len(recipients)
    read = sum(r["read"] for r in recipients)
    answered = sum(r["reply"] == "answered" for r in recipients)

    if not message["expects_reply"]:
        state = "read" if read == total else "unread"
    elif message["closed_at"] is not None:
        state = "closed"
    elif answered and (answered == total or message["expects_reply"] == "one"):
        state = "answered"
    elif any(r["reply"] == "needs_user" for r in recipients):
        state = "needs_user"
    else:
        state = "waiting" if read else "unread"
    return {"state": state, "read": read, "total": total, "answered": answered, "recipients": recipients}
