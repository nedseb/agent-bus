"""Topics: names, and which sessions follow them. Every function takes an open connection.

Membership belongs to a session (`session_key`), not to its address: a session known under two names, before and after
the update that gave it an address, has the same topics.
"""

from __future__ import annotations

import re
import sqlite3
import unicodedata
from typing import Any

from . import presence
from .session_state import REACHABLE_SECONDS

LISTED_SECONDS = 30 * 86400.0  # a topic without active member stays listed this long after its last message
MAX_NAME_LENGTH = 40


class UnknownTopic(ValueError):
    """The topic does not exist; `topics` lists those that do."""

    def __init__(self, name: str, topics: list[str]) -> None:
        super().__init__(f"Unknown topic #{name}.")
        self.topics = topics


# A direct message for the session `:key` using the name `:agent`. The name alone is enough only when nobody had it
# when the message was sent: another session may have had it since.
FOR_SESSION = "(m.to_key = :key OR (m.to_agent = :agent AND m.to_key = :agent))"

# The same, and the messages to a topic or to every session: they are for the sessions they reached when they were sent.
ADDRESSED = f"""({FOR_SESSION}
    OR m.id IN (SELECT message_id FROM message_recipients WHERE session_key = :key))"""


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


def require_topic(conn: sqlite3.Connection, name: str, now: float) -> str:
    """Return the canonical name of an existing topic, or raise UnknownTopic."""
    topic = normalize_topic(name)
    if conn.execute("SELECT 1 FROM topics WHERE name = ?", (topic,)).fetchone() is None:
        raise UnknownTopic(topic, [str(t["name"]) for t in list_topics(conn, now)])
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
    require_topic(conn, topic, now)
    _set(conn, session_key, topic, "member", "agent", now)
    _leave_folder(conn, session_key, topic, now)


def leave(conn: sqlite3.Connection, session_key: str, name: str, now: float) -> None:
    topic = require_topic(conn, name, now)
    choice = _user_choice(conn, session_key, topic)
    if choice == "member":
        raise ValueError(f"The user placed this session in #{topic}.")
    if not choice and topic in member_topics(conn, session_key):
        _set(conn, session_key, topic, "left", "agent", now)


def set_by_user(conn: sqlite3.Connection, session_key: str, name: str, member: bool | None, now: float) -> None:
    """Apply the user's choice, which the agent cannot change; None gives the choice back to the agent.

    Placing a session adds a topic: it stays in the others, that of its folder included."""
    topic = normalize_topic(name)
    if member is None:
        conn.execute(
            "UPDATE topic_members SET set_by = 'agent' WHERE session_key = ? AND topic = ? AND set_by = 'user'",
            (session_key, topic),
        )
        # A notice not yet told would now be wrong: the agent decides again
        conn.execute("DELETE FROM topic_notices WHERE session_key = ? AND topic = ?", (session_key, topic))
        return
    _create(conn, topic, now)
    _set(conn, session_key, topic, "member" if member else "left", "user", now)
    conn.execute(
        "INSERT OR REPLACE INTO topic_notices (session_key, topic, member) VALUES (?, ?, ?)",
        (session_key, topic, int(member)),
    )


def user_choices(conn: sqlite3.Connection, session_key: str) -> dict[str, str]:
    """Return {topic: "member" or "left"} for the topics where the user decides instead of the agent."""
    rows = conn.execute(
        "SELECT topic, state FROM topic_members WHERE session_key = ? AND set_by = 'user' ORDER BY topic",
        (session_key,),
    ).fetchall()
    return {str(r["topic"]): str(r["state"]) for r in rows}


def take_notices(conn: sqlite3.Connection, session_key: str, keep: bool) -> dict[str, bool]:
    """Return {topic: placed} for the choices of the user not yet told, and forget them unless `keep` is set."""
    rows = conn.execute(
        "SELECT topic, member FROM topic_notices WHERE session_key = ? ORDER BY topic", (session_key,)
    ).fetchall()
    if rows and not keep:
        conn.execute("DELETE FROM topic_notices WHERE session_key = ?", (session_key,))
    return {str(r["topic"]): bool(r["member"]) for r in rows}


def identify(conn: sqlite3.Connection, agent_id: str, old: str, new: str) -> None:
    """Give a session its identifier, once the bus learns it: until then, its name was its key.

    What was read, sent and received under this name follows the session.
    """
    _copy_members(conn, old, new)
    params = {"old": old, "new": new, "agent": agent_id}
    conn.execute("UPDATE agents SET session_key = :new WHERE agent_id = :agent", params)
    if conn.execute("SELECT 1 FROM agents WHERE session_key = :old", params).fetchone():
        return
    for table, key in (
        ("message_reads", "session_key"),
        ("messages", "from_key"),
        ("messages", "to_key"),
        ("message_recipients", "session_key"),
        ("message_absent", "session_key"),
        ("message_reminders", "session_key"),
        ("session_titles", "session_key"),
        ("user_waits", "session_key"),
        ("topic_notices", "session_key"),
    ):
        conn.execute(f"UPDATE OR IGNORE {table} SET {key} = :new WHERE {key} = :old", params)
    conn.execute(
        """
        INSERT INTO missed_notices (session_key, topic, missed)
        SELECT :new, topic, missed FROM missed_notices WHERE session_key = :old
        ON CONFLICT(session_key, topic) DO UPDATE SET missed = missed + excluded.missed
        """,
        params,
    )
    conn.execute("DELETE FROM missed_notices WHERE session_key = :old", params)
    conn.execute("DELETE FROM topic_notices WHERE session_key = :old", params)  # the target's own are more recent
    conn.execute("DELETE FROM topic_members WHERE session_key = :old", params)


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
    signs = presence.read(conn, now)
    rows = conn.execute("SELECT * FROM agents ORDER BY last_seen, registered_at").fetchall()
    return {str(r["session_key"]): str(r["agent_id"]) for r in rows if signs.state(r).reachable}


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


def snapshot_absent(conn: sqlite3.Connection, message_id: int, target: str, sender_key: str, now: float) -> None:
    """Remember the absent sessions, but the sender, that `#topic` or `all` would reach: they do not receive it."""
    signs = presence.read(conn, now)
    latest: dict[str, sqlite3.Row] = {}
    for row in conn.execute("SELECT * FROM agents ORDER BY last_seen, registered_at").fetchall():
        latest[str(row["session_key"])] = row
    absent = {key for key, row in latest.items() if not signs.state(row).reachable} - {sender_key}
    if target != "all":
        rows = conn.execute(
            "SELECT session_key FROM topic_members WHERE topic = ? AND state = 'member'", (target.removeprefix("#"),)
        ).fetchall()
        absent &= {r["session_key"] for r in rows}
    conn.executemany(
        "INSERT INTO message_absent (message_id, session_key) VALUES (?, ?)", [(message_id, key) for key in absent]
    )


def absent_of(conn: sqlite3.Connection, message_id: int) -> list[dict[str, Any]]:
    """Return the absent sessions that did not receive a message, still known to the bus, with what tells them apart."""
    found = {}
    rows = conn.execute(
        """
        SELECT a.* FROM message_absent x JOIN agents a ON a.session_key = x.session_key
        WHERE x.message_id = ? ORDER BY a.last_seen, a.registered_at
        """,
        (message_id,),
    ).fetchall()
    for row in rows:
        found[row["session_key"]] = {
            "agent": row["agent_id"],
            "repo": row["repo"],
            "task": row["task"],
            "last_seen": row["last_seen"],
        }
    return sorted(found.values(), key=lambda a: str(a["agent"]))


def message_topic(
    conn: sqlite3.Connection, explicit: str, reply_to: int | None, sender_key: str, target: str, now: float
) -> str:
    """Return the topic a message is filed under, or ''. It never decides who receives the message."""
    if target.startswith("#"):
        return target[1:]
    if explicit:
        return require_topic(conn, explicit, now)
    if reply_to is not None:
        parent = conn.execute("SELECT topic FROM messages WHERE id = ?", (reply_to,)).fetchone()
        if parent and parent["topic"]:
            return str(parent["topic"])
    if target == "all":
        return ""
    shared = set(member_topics(conn, sender_key)) & set(member_topics(conn, agent_key(conn, target)))
    return shared.pop() if len(shared) == 1 else ""


# The key under which the missed messages to every session are counted: no topic can have this name.
EVERY_SESSION = "all"


def note_absence(conn: sqlite3.Connection, agent_id: str, now: float) -> None:
    """Count, per topic and for every session, the messages a returning session was away for too long to receive.

    Call it before its contact is recorded. The counts are kept until a client takes them.
    """
    session_key = agent_key(conn, agent_id)
    row = conn.execute("SELECT MAX(last_seen) AS seen FROM agents WHERE session_key = ?", (session_key,)).fetchone()
    if row["seen"] is None or row["seen"] >= now - REACHABLE_SECONDS:
        return
    conn.execute(
        """
        INSERT INTO missed_notices (session_key, topic, missed)
        SELECT t.session_key, m.topic, COUNT(*)
        FROM messages m
        JOIN topic_members t ON t.topic = m.topic AND t.session_key = ? AND t.state = 'member'
        WHERE m.to_agent = '#' || m.topic AND m.created_at > ?
          AND NOT EXISTS (
              SELECT 1 FROM message_recipients r WHERE r.message_id = m.id AND r.session_key = t.session_key
          )
        GROUP BY m.topic
        ON CONFLICT(session_key, topic) DO UPDATE SET missed = missed + excluded.missed
        """,
        (session_key, row["seen"]),
    )
    conn.execute(
        """
        INSERT INTO missed_notices (session_key, topic, missed)
        SELECT x.session_key, ?, COUNT(*)
        FROM messages m JOIN message_absent x ON x.message_id = m.id AND x.session_key = ?
        WHERE m.to_agent = 'all' AND m.created_at > ?
        GROUP BY x.session_key
        ON CONFLICT(session_key, topic) DO UPDATE SET missed = missed + excluded.missed
        """,
        (EVERY_SESSION, session_key, row["seen"]),
    )


def take_missed(conn: sqlite3.Connection, session_key: str, keep: bool) -> dict[str, int]:
    """Return the counts recorded by `note_absence`, and forget them unless `keep` is set."""
    rows = conn.execute(
        "SELECT topic, missed FROM missed_notices WHERE session_key = ? ORDER BY topic", (session_key,)
    ).fetchall()
    if rows and not keep:
        conn.execute("DELETE FROM missed_notices WHERE session_key = ?", (session_key,))
    return {str(r["topic"]): int(r["missed"]) for r in rows}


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
