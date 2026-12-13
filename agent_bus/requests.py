"""State of a message: who has read it, who has answered, and what is still expected."""

from __future__ import annotations

import sqlite3
from typing import Any

from . import user_waits

# What a reply does, from its `awaiting_user`. After the user wrote to the agent, the request waits for the agent again.
_REPLY = {0: "answered", user_waits.WAITS: "needs_user", user_waits.WAITED: ""}
EXPECTS = ("", "one", "everyone")  # nobody has to reply, one reply is enough, every recipient must reply


# The reply `r` reaches the session that asked. Its name alone is enough only if this session has no identifier:
# another session may have taken the name since.
_REACHES_ASKER = """(
    (r.to_agent = :asker AND :asker_key IN ('', :asker))
    OR (:asker_key != '' AND r.to_key = :asker_key)
    OR EXISTS (SELECT 1 FROM message_recipients t WHERE t.message_id = r.id AND t.session_key = :asker_key)
)"""


def record_author(conn: sqlite3.Connection, message_id: int) -> None:
    """Give a new reply to the session that really wrote it, when it was sent under the plain name of its client.

    The MCP server of a session whose hooks do not run only knows this name. When it replies to a direct message,
    from the machine and folder of its recipient, the recipient is the author. This is done once, when the reply is
    sent: folders and names change later. A reply that misses the asker answers nothing, and keeps its sender.
    """
    request = conn.execute(
        """
        SELECT m.from_agent, m.from_key, m.to_key FROM messages r
        JOIN messages m ON m.id = r.reply_to
        JOIN agents a ON a.agent_id = m.to_agent AND a.session_key = m.to_key
        JOIN agents s ON s.client_type = a.client_type AND s.hostname = a.hostname AND s.repo = a.repo
        WHERE r.id = ? AND r.from_key = r.from_agent AND m.to_key != m.to_agent AND s.repo != ''
          AND s.agent_id = r.from_agent AND s.agent_id = s.client_type || '@' || s.hostname
        """,
        (message_id,),
    ).fetchone()
    if request is not None:
        conn.execute(
            f"UPDATE messages AS r SET from_key = :author WHERE r.id = :id AND {_REACHES_ASKER}",
            {
                "id": message_id,
                "author": request["to_key"],
                "asker": request["from_agent"],
                "asker_key": request["from_key"],
            },
        )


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
        f"""
        SELECT r.id, r.awaiting_user FROM messages r
        WHERE r.reply_to = :message AND r.id > :message
          AND (r.from_key = :key OR (:direct AND r.from_agent = :agent))
          AND {_REACHES_ASKER}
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
    reply = "" if last_reply is None else _REPLY[last_reply["awaiting_user"]]
    return {
        "agent_id": agent_id,
        "read": read is not None or last_reply is not None,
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


def sessions_awaiting_user(conn: sqlite3.Connection, now: float) -> set[str]:
    """Return the keys of the sessions whose last answer to an open request is that they wait for their user."""
    requests = conn.execute(
        """
        SELECT * FROM messages WHERE expects_reply != '' AND id IN (
            SELECT reply_to FROM messages WHERE awaiting_user = ? AND created_at >= ?
        )
        """,
        (user_waits.WAITS, now - user_waits.RECENT_SECONDS),
    ).fetchall()
    keys = set()
    for request in requests:
        status = message_status(conn, request)
        if status["state"] in ("answered", "closed"):
            continue
        for recipient in status["recipients"]:
            if recipient["reply"] == "needs_user":
                reply = conn.execute("SELECT from_key FROM messages WHERE id = ?", (recipient["reply_id"],)).fetchone()
                keys.add(str(reply["from_key"]))
    return keys
