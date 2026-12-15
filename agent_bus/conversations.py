"""Conversations: a message that replies to nothing known, and everything that replies to it, directly or not.

The page lists them instead of messages. Every function takes an open connection.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from . import lifetime
from .titles import one_line
from .user import USER

MAX_TITLE = 200

Row = sqlite3.Row


@dataclass
class Conversation:
    """Messages in order, without their bodies; the first one gives its number to the conversation."""

    messages: list[Row]
    topic: str = ""  # where the page files it: recipients do not depend on it
    waiting: list[lifetime.Request] = field(default_factory=list)  # its requests, while it is active
    archived: bool = False

    @property
    def id(self) -> int:
        return int(self.messages[0]["id"])

    @property
    def at(self) -> float:
        return float(self.messages[-1]["created_at"])

    @property
    def unseen(self) -> int:
        return sum(not message["seen"] for message in self.messages)

    def approvals(self) -> list[dict[str, Any]]:
        """Return the replies that wait for the user, oldest first."""
        sent = {message["id"]: message["created_at"] for message in self.messages}
        found = [
            {"request": row["id"], "reply": r["reply_id"], "agent": r["agent_id"], "at": sent[r["reply_id"]]}
            for row, status in self.waiting
            for r in status["recipients"]
            if r["reply"] == "needs_user"
        ]
        return sorted(found, key=lambda approval: approval["at"])

    def questions(self) -> list[dict[str, Any]]:
        """Return the requests of agents that the user has not answered, oldest first."""
        return [
            {"message": row["id"], "agent": row["from_agent"], "at": row["created_at"]}
            for row, _ in self.waiting
            if row["to_agent"] == USER
        ]

    def awaited_since(self) -> float | None:
        """Return since when something waits for the user here, if anything does."""
        return min((found["at"] for found in self.approvals() + self.questions()), default=None)

    def group(self) -> str:
        if self.awaited_since() is not None:
            return "approval"
        return "running" if self.waiting else "recent"


def _add_requests(reading: lifetime.Reading, of_number: Mapping[int, Conversation]) -> None:
    """Add to the active conversations their requests that still wait."""
    rows = reading.conn.execute("SELECT * FROM messages WHERE expects_reply != '' AND closed_at IS NULL ORDER BY id")
    for row in rows.fetchall():
        conversation = of_number[row["conversation"]]
        if not conversation.archived and reading.waits(row):
            conversation.waiting.append((row, reading.status(row)))


def every(conn: sqlite3.Connection, now: float, reading: lifetime.Reading | None = None) -> list[Conversation]:
    """Return all the conversations, in the order of their first message. Give the `reading` of the operation, if any."""
    reading = reading or lifetime.Reading(conn, now)
    active = reading.active_set()
    of_number: dict[int, Conversation] = {}
    found = []
    for row in conn.execute(
        """
        SELECT id, conversation, from_agent, to_agent, from_key, to_key, topic, subject, expects_reply, created_at,
          EXISTS (SELECT 1 FROM user_seen s WHERE s.message_id = m.id) AS seen
        FROM messages m ORDER BY id
        """
    ):
        conversation = of_number.get(row["conversation"])
        if conversation is None:
            conversation = of_number[row["conversation"]] = Conversation([], archived=row["conversation"] not in active)
            found.append(conversation)
        conversation.messages.append(row)

    followed: dict[str, list[str]] = {}
    for row in conn.execute("SELECT session_key, topic FROM topic_members WHERE state = 'member'"):
        followed.setdefault(row["session_key"], []).append(row["topic"])
    for conversation in found:
        first = conversation.messages[0]
        # The user follows no topic: their messages go where the other works
        of_session = followed.get(first["to_key" if first["from_key"] == USER else "from_key"], [])
        conversation.topic = first["topic"]
        if not first["topic"] and first["to_agent"] != "all" and len(of_session) == 1:
            conversation.topic = of_session[0]
    _add_requests(reading, of_number)
    return found


def in_view(
    conn: sqlite3.Connection, conversations: Iterable[Conversation], kind: str, value: str
) -> list[Conversation]:
    """Keep those of a view: 'all', a 'topic', one 'conversation' (any of its messages), or those of a 'session' (its
    key), which can be limited to what it 'sent' or 'received'."""
    if kind == "topic":
        return [c for c in conversations if c.topic == value]
    if kind == "conversation":
        return [c for c in conversations if any(m["id"] == int(value) for m in c.messages)]
    if kind in ("session", "sent", "received"):
        return of_session(conn, conversations, value, sent=kind != "received", received=kind != "sent")
    return list(conversations)


def of_session(
    conn: sqlite3.Connection,
    conversations: Iterable[Conversation],
    key: str,
    sent: bool = True,
    received: bool = True,
    announcements: bool = True,
) -> list[Conversation]:
    """Keep those where a session wrote, or received a message: for it, or for its group.

    Without `announcements`, a message to its group only counts when it expects a reply.
    """
    rows = conn.execute(
        """
        SELECT r.message_id FROM message_recipients r JOIN messages m ON m.id = r.message_id
        WHERE r.session_key = ? AND (? OR m.expects_reply != '')
        """,
        (key, announcements),
    )
    with_group = {row["message_id"] for row in rows}
    return [
        c
        for c in conversations
        if any(
            (sent and m["from_key"] == key) or (received and (m["to_key"] == key or m["id"] in with_group))
            for m in c.messages
        )
    ]


def message_title(conn: sqlite3.Connection, row: Row) -> str:
    """Return the subject of a message, or its first line."""
    if row["subject"].strip():
        return one_line(row["subject"], MAX_TITLE)
    body = conn.execute("SELECT body FROM messages WHERE id = ?", (row["id"],)).fetchone()["body"].strip()
    return one_line(body.split("\n", 1)[0], MAX_TITLE)


def _pending(request: lifetime.Request) -> dict[str, Any]:
    row, status = request
    return {
        "request": row["id"],
        "to": row["to_agent"],
        "expects_reply": row["expects_reply"],
        "answered": status["answered"],
        "total": status["total"],
        "missing": [r["agent_id"] for r in status["recipients"] if not r["reply"]],
    }


def summary(conn: sqlite3.Connection, conversation: Conversation) -> dict[str, Any]:
    """Return what the list shows of a conversation."""
    first = conversation.messages[0]
    title = message_title(conn, first)
    last_subject = next(
        (one_line(m["subject"], MAX_TITLE) for m in conversation.messages[::-1] if m["subject"].strip()), ""
    )
    people: dict[str, None] = {}  # in the order in which they appear
    for message in conversation.messages:
        people[message["from_agent"]] = None
        if not _is_group(message["to_agent"]):
            people[message["to_agent"]] = None
    return {
        "id": conversation.id,
        "title": title,
        "last_subject": "" if _bare(last_subject) == _bare(title) else last_subject,
        "topic": conversation.topic,
        "to": first["to_agent"] if _is_group(first["to_agent"]) else "",
        "people": list(people),
        "count": len(conversation.messages),
        "at": conversation.at,
        "unseen": conversation.unseen,
        "group": conversation.group(),
        "archived": conversation.archived,
        "approvals": conversation.approvals(),
        "questions": conversation.questions(),
        "pending": [_pending(request) for request in conversation.waiting],
    }


def close(conn: sqlite3.Connection, conversation: int, now: float) -> None:
    """Stop waiting for the replies that are missing in a conversation."""
    reading = lifetime.Reading(conn, now)
    for found in in_view(conn, every(conn, now, reading), "conversation", str(conversation)):
        for message in found.messages:
            row = conn.execute("SELECT * FROM messages WHERE id = ?", (message["id"],)).fetchone()
            if row["expects_reply"] and reading.waits(row):
                conn.execute("UPDATE messages SET closed_at = ? WHERE id = ?", (now, row["id"]))


def _is_group(target: str) -> bool:
    return target == "all" or target.startswith("#")


def _bare(subject: str) -> str:
    """Return a subject without the marks of a reply: "Re: Login" is not another subject."""
    while subject[:3].lower() == "re:":
        subject = subject[3:].lstrip()
    return subject
