"""Topics: names, and which sessions follow them. Every function takes an open connection.

Membership belongs to a session (`session_key`), not to a name: a session keeps its topics, and the
user's corrections, when it changes its name with `bus_register`.
"""

from __future__ import annotations

import json
import re
import sqlite3
import time
import unicodedata
from typing import Any

ACTIVE_SECONDS = 86400.0  # sessions never sign off: past this delay they no longer count
LISTED_SECONDS = 30 * 86400.0  # a topic without active member stays listed this long after its last message
MAX_NAME_LENGTH = 40
WATCHING_TTL_SECONDS = 15  # watcher polls every ~2s
WAKEABLE_CLIENTS = ("claude", "codex")


class UnknownTopic(ValueError):
    """The topic does not exist; `topics` lists those that do."""

    def __init__(self, name: str, topics: list[str]) -> None:
        super().__init__(f"Unknown topic #{name}.")
        self.topics = topics


def load_metadata(raw: str | None) -> dict[str, Any]:
    try:
        meta = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        return {}
    return meta if isinstance(meta, dict) else {}


def is_watching(metadata: dict[str, Any], now: float) -> bool:
    """Tell whether an `agent-bus-watch` polled for this agent in the last seconds."""
    watching_at = metadata.get("watching_at")
    return isinstance(watching_at, (int, float)) and now - float(watching_at) <= WATCHING_TTL_SECONDS


def normalize_topic(name: str) -> str:
    """Return the canonical form of a topic name, so that "#Wiki" and "wiki" are the same topic."""
    text = unicodedata.normalize("NFKD", name.strip().removeprefix("#")).lower()
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"[^a-z0-9._-]+", "-", text).strip("-")[:MAX_NAME_LENGTH].rstrip("-")
    if not text or text == "all":
        raise ValueError(f"Invalid topic name: {name!r}. Use letters, digits, '.', '_' or '-' (not 'all').")
    return text


def agent_key(conn: sqlite3.Connection, agent_id: str) -> str:
    row = conn.execute("SELECT session_key FROM agents WHERE agent_id = ?", (agent_id,)).fetchone()
    return str(row["session_key"]) if row else agent_id


def require_topic(conn: sqlite3.Connection, name: str) -> str:
    """Return the canonical name of an existing topic, or raise UnknownTopic."""
    topic = normalize_topic(name)
    if conn.execute("SELECT 1 FROM topics WHERE name = ?", (topic,)).fetchone() is None:
        raise UnknownTopic(topic, [str(t["name"]) for t in list_topics(conn, time.time())])
    return topic


def member_topics(conn: sqlite3.Connection, session_key: str) -> list[str]:
    rows = conn.execute(
        "SELECT topic FROM topic_members WHERE session_key = ? AND state = 'member' ORDER BY topic", (session_key,)
    ).fetchall()
    return [str(r["topic"]) for r in rows]


def _create(conn: sqlite3.Connection, topic: str, now: float) -> None:
    conn.execute("INSERT OR IGNORE INTO topics (name, created_at) VALUES (?, ?)", (topic, now))


def _set(conn: sqlite3.Connection, session_key: str, topic: str, state: str, set_by: str, now: float) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO topic_members (session_key, topic, state, set_by, updated_at) VALUES (?, ?, ?, ?, ?)",
        (session_key, topic, state, set_by, now),
    )


def _user_choice(conn: sqlite3.Connection, session_key: str, topic: str) -> str:
    row = conn.execute(
        "SELECT state FROM topic_members WHERE session_key = ? AND topic = ? AND set_by = 'user'", (session_key, topic)
    ).fetchone()
    return str(row["state"]) if row else ""


def _leave_folder(conn: sqlite3.Connection, session_key: str, joined: str, now: float) -> None:
    conn.execute(
        """
        UPDATE topic_members SET state = 'left', updated_at = ?
        WHERE session_key = ? AND topic != ? AND set_by = 'folder' AND state = 'member'
        """,
        (now, session_key, joined),
    )


def join_folder(conn: sqlite3.Connection, session_key: str, folder: str, now: float) -> None:
    """Put a session that never had any topic in the topic of its folder."""
    if conn.execute("SELECT 1 FROM topic_members WHERE session_key = ? LIMIT 1", (session_key,)).fetchone():
        return
    try:
        topic = normalize_topic(folder)
    except ValueError:
        return
    _create(conn, topic, now)
    _set(conn, session_key, topic, "member", "folder", now)


def join(conn: sqlite3.Connection, session_key: str, name: str, create: bool, now: float) -> None:
    topic = normalize_topic(name)
    choice = _user_choice(conn, session_key, topic)
    if choice == "left":
        raise ValueError(f"The user removed this session from #{topic}.")
    if choice == "member":
        return
    if create:
        _create(conn, topic, now)
    require_topic(conn, topic)
    _set(conn, session_key, topic, "member", "agent", now)
    _leave_folder(conn, session_key, topic, now)


def leave(conn: sqlite3.Connection, session_key: str, name: str, now: float) -> None:
    topic = require_topic(conn, name)
    choice = _user_choice(conn, session_key, topic)
    if choice == "member":
        raise ValueError(f"The user placed this session in #{topic}.")
    if not choice and topic in member_topics(conn, session_key):
        _set(conn, session_key, topic, "left", "agent", now)


def set_by_user(conn: sqlite3.Connection, session_key: str, name: str, member: bool | None, now: float) -> None:
    """Apply the user's choice, which the agent cannot change; None gives the choice back to the agent."""
    topic = normalize_topic(name)
    if member is None:
        conn.execute(
            "UPDATE topic_members SET set_by = 'agent' WHERE session_key = ? AND topic = ? AND set_by = 'user'",
            (session_key, topic),
        )
        return
    _create(conn, topic, now)
    _set(conn, session_key, topic, "member" if member else "left", "user", now)
    if member:
        _leave_folder(conn, session_key, topic, now)


def change_key(conn: sqlite3.Connection, agent_id: str, old: str, new: str, known_session: bool) -> None:
    """Give `agent_id` a new session key, and carry over what its session had under the old one.

    `known_session` says that `old` is a real session id, and not a name used while waiting for one.
    """
    if old == new:
        return
    if not known_session and old != agent_id:
        # This generic name was taken over by a renamed session: another session is now using it.
        conn.execute("UPDATE agents SET session_key = ? WHERE agent_id = ?", (new, agent_id))
        return
    _copy_members(conn, old, new)
    if known_session:
        conn.execute("UPDATE agents SET session_key = ? WHERE agent_id = ?", (new, agent_id))
    else:
        conn.execute("UPDATE agents SET session_key = ? WHERE session_key = ?", (new, old))
    # Messages that another name of the old session has read stay with it
    conn.execute(
        """
        UPDATE OR IGNORE message_recipients SET session_key = ?
        WHERE session_key = ? AND NOT EXISTS (
            SELECT 1 FROM message_reads r JOIN agents a ON a.agent_id = r.agent_id
            WHERE r.message_id = message_recipients.message_id AND a.session_key = ?
        )
        """,
        (new, old, old),
    )
    if conn.execute("SELECT 1 FROM agents WHERE session_key = ? LIMIT 1", (old,)).fetchone() is None:
        conn.execute("DELETE FROM topic_members WHERE session_key = ?", (old,))


def _copy_members(conn: sqlite3.Connection, old: str, new: str) -> None:
    """Copy topic rows; those the target already has win, except against a choice of the user."""
    conn.execute(
        """
        INSERT INTO topic_members (session_key, topic, state, set_by, updated_at)
        SELECT ?, topic, state, set_by, updated_at FROM topic_members WHERE session_key = ?
        ON CONFLICT(session_key, topic) DO UPDATE SET
            state = excluded.state, set_by = excluded.set_by, updated_at = excluded.updated_at
        WHERE excluded.set_by = 'user' AND topic_members.set_by != 'user'
        """,
        (new, old),
    )


def current_names(conn: sqlite3.Connection, now: float) -> dict[str, str]:
    """Return {session_key: agent_id} for the active sessions, with the name each used last."""
    rows = conn.execute(
        "SELECT session_key, agent_id FROM agents WHERE last_seen >= ? ORDER BY last_seen, registered_at",
        (now - ACTIVE_SECONDS,),
    ).fetchall()
    return {str(r["session_key"]): str(r["agent_id"]) for r in rows}


def recipients(conn: sqlite3.Connection, target: str, sender_key: str, now: float) -> dict[str, str]:
    """Return {session_key: agent_id} for the active sessions that `#topic` or `all` reaches."""
    names = current_names(conn, now)
    names.pop(sender_key, None)
    if target == "all":
        return names
    rows = conn.execute(
        "SELECT session_key FROM topic_members WHERE topic = ? AND state = 'member'", (target.removeprefix("#"),)
    ).fetchall()
    members = {r["session_key"] for r in rows}
    return {key: name for key, name in names.items() if key in members}


def snapshot_recipients(conn: sqlite3.Connection, message_id: int, target: str, sender_key: str, now: float) -> int:
    """Freeze who receives a message sent to several sessions; return how many they are."""
    found = recipients(conn, target, sender_key, now)
    conn.executemany(
        "INSERT INTO message_recipients (message_id, session_key, agent_id) VALUES (?, ?, ?)",
        [(message_id, key, name) for key, name in found.items()],
    )
    return len(found)


def wakeable(conn: sqlite3.Connection, message_target: str, sender_key: str, now: float) -> list[str]:
    """Return the recipients of a group message that the wake daemon can wake now: idle, without a watcher."""
    names = set(recipients(conn, message_target, sender_key, now).values())
    found = []
    for row in conn.execute("SELECT agent_id, client_type, metadata FROM agents WHERE status = 'idle'").fetchall():
        if row["agent_id"] not in names or row["client_type"] not in WAKEABLE_CLIENTS:
            continue
        if not is_watching(load_metadata(row["metadata"]), now):
            found.append(str(row["agent_id"]))
    return sorted(found)


def message_topic(conn: sqlite3.Connection, explicit: str, reply_to: int | None, sender_key: str, target: str) -> str:
    """Return the topic a message is filed under, or ''. It never decides who receives the message."""
    if target.startswith("#"):
        return target[1:]
    if explicit:
        return require_topic(conn, explicit)
    if reply_to is not None:
        parent = conn.execute("SELECT topic FROM messages WHERE id = ?", (reply_to,)).fetchone()
        if parent and parent["topic"]:
            return str(parent["topic"])
    if target == "all":
        return ""
    shared = set(member_topics(conn, sender_key)) & set(member_topics(conn, agent_key(conn, target)))
    return shared.pop() if len(shared) == 1 else ""


def missed_messages(conn: sqlite3.Connection, session_key: str, now: float) -> dict[str, int]:
    """Count, per topic, the messages sent while this session was away for too long to receive them."""
    row = conn.execute("SELECT MAX(last_seen) AS seen FROM agents WHERE session_key = ?", (session_key,)).fetchone()
    if row["seen"] is None or row["seen"] >= now - ACTIVE_SECONDS:
        return {}
    rows = conn.execute(
        """
        SELECT m.topic, COUNT(*) AS missed
        FROM messages m
        JOIN topic_members t ON t.topic = m.topic AND t.session_key = ? AND t.state = 'member'
        WHERE m.to_agent = '#' || m.topic AND m.created_at > ?
          AND NOT EXISTS (
              SELECT 1 FROM message_recipients r WHERE r.message_id = m.id AND r.session_key = t.session_key
          )
        GROUP BY m.topic ORDER BY m.topic
        """,
        (session_key, row["seen"]),
    ).fetchall()
    return {r["topic"]: r["missed"] for r in rows}


def list_topics(conn: sqlite3.Connection, now: float) -> list[dict[str, Any]]:
    """List the topics with an active member or a recent message."""
    names = current_names(conn, now)
    members: dict[str, list[str]] = {}
    for r in conn.execute("SELECT topic, session_key FROM topic_members WHERE state = 'member'").fetchall():
        if r["session_key"] in names:
            members.setdefault(r["topic"], []).append(names[r["session_key"]])
    rows = conn.execute(
        """
        SELECT t.name, MAX(m.created_at) AS last_message_at
        FROM topics t LEFT JOIN messages m ON m.topic = t.name
        GROUP BY t.name ORDER BY t.name
        """
    ).fetchall()
    return [
        {"name": r["name"], "members": sorted(members.get(r["name"], [])), "last_message_at": r["last_message_at"]}
        for r in rows
        if r["name"] in members or (r["last_message_at"] or 0.0) >= now - LISTED_SECONDS
    ]
