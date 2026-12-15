"""State of a message: who has read it, who has answered, and what is still expected."""

from __future__ import annotations

import sqlite3
from typing import Any

from . import user_waits
from .user import USER

# What a reply does, from its `awaiting_user`. After the user wrote to the agent, the request waits for the agent again.
_REPLY = {0: "answered", user_waits.WAITS: "needs_user", user_waits.WAITED: ""}
Request = tuple[sqlite3.Row, dict[str, Any]]  # a message and its status
EXPECTS = ("", "one", "everyone")  # nobody has to reply, one reply is enough, every recipient must reply


# The reply `r` reaches the session that asked. Its name alone is enough only if this session has no identifier:
# another session may have taken the name since.
_REACHES_ASKER = """(
    (r.to_agent = :asker AND :asker_key IN ('', :asker))
    OR (:asker_key != '' AND r.to_key = :asker_key)
    OR EXISTS (SELECT 1 FROM message_recipients t WHERE t.message_id = r.id AND t.session_key = :asker_key)
)"""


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
    closed for a request, or nobody for a request to a group that reached no session.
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
    elif not direct and not total:
        state = "nobody"
    elif answered and (answered == total or message["expects_reply"] == "one") and message["from_key"] != USER:
        # A question of the user waits until they settle it: "Not mine" is a reply, not a solution
        state = "answered"
    elif any(r["reply"] == "needs_user" for r in recipients):
        state = "needs_user"
    else:
        state = "waiting" if read else "unread"
    return {"state": state, "read": read, "total": total, "answered": answered, "recipients": recipients}


def is_waiting(status: dict[str, Any]) -> bool:
    return status["state"] not in ("answered", "closed", "nobody")
