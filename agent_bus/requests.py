"""State of a message: who has read it, who has answered, and what is still expected."""

from __future__ import annotations

import sqlite3
from typing import Any

EXPECTS = ("", "one", "everyone")  # nobody has to reply, one reply is enough, every recipient must reply


def author_key(conn: sqlite3.Connection, from_agent: str, sender_key: str, reply_to: int | None) -> str:
    """Return the key of the session that a new message comes from.

    The MCP server of a session whose hooks do not run only knows the plain name of its client. When this name
    replies to a direct message, from the machine and folder of its recipient, the recipient is the author. This
    is recorded once, when the reply is sent: folders and names change later.
    """
    if reply_to is None or sender_key != from_agent:
        return sender_key
    recipient = conn.execute(
        """
        SELECT m.to_key FROM messages m
        JOIN agents r ON r.agent_id = m.to_agent
        JOIN agents s ON s.client_type = r.client_type AND s.hostname = r.hostname AND s.repo = r.repo
        WHERE m.id = ? AND m.to_key != m.to_agent AND s.repo != ''
          AND s.agent_id = ? AND s.agent_id = s.client_type || '@' || s.hostname
        """,
        (reply_to, from_agent),
    ).fetchone()
    return str(recipient["to_key"]) if recipient else sender_key


def _recipient_status(
    conn: sqlite3.Connection, message: sqlite3.Row, session_key: str, agent_id: str, direct: bool
) -> dict[str, Any]:
    params = {
        "message": message["id"],
        "key": session_key,
        "agent": agent_id,
        "direct": direct,
        "asker": message["from_agent"],
        "asker_key": message["from_key"],
    }
    # Keys identify sessions, whatever their names. A direct message is for whoever holds the name.
    last_reply = conn.execute(
        """
        SELECT r.id, r.awaiting_user FROM messages r
        WHERE r.reply_to = :message AND r.id > :message
          AND (r.from_key = :key OR (:direct AND r.from_agent = :agent))
          AND (  -- the reply must reach the session that asked
              r.to_agent = :asker
              OR (:asker_key != '' AND r.to_key = :asker_key)
              OR EXISTS (SELECT 1 FROM message_recipients t WHERE t.message_id = r.id AND t.session_key = :asker_key)
          )
        ORDER BY r.id DESC LIMIT 1
        """,
        params,
    ).fetchone()
    read = conn.execute(
        """
        SELECT 1 FROM message_reads
        WHERE message_id = :message AND state = 'read' AND (:direct OR session_key = :key) LIMIT 1
        """,
        params,
    ).fetchone()
    reply = "" if last_reply is None else "needs_user" if last_reply["awaiting_user"] else "answered"
    return {
        "agent_id": agent_id,
        "read": read is not None or bool(reply),
        "reply": reply,
        "reply_id": last_reply["id"] if last_reply else None,
    }


def message_status(conn: sqlite3.Connection, message: sqlite3.Row) -> dict[str, Any]:
    """Return the state of a message and of each of its recipients.

    `state` is read or unread for a piece of information; unread, waiting, needs_user, answered or
    closed for a request.
    """
    target = message["to_agent"]
    direct = target != "all" and not target.startswith("#")
    if direct:
        sessions = [(message["to_key"], target)]
    else:
        rows = conn.execute(
            "SELECT session_key, agent_id FROM message_recipients WHERE message_id = ? ORDER BY agent_id",
            (message["id"],),
        ).fetchall()
        sessions = [(r["session_key"], r["agent_id"]) for r in rows]
    recipients = [_recipient_status(conn, message, key, name, direct) for key, name in sessions]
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
