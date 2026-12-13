"""Decisions of the user that block a session: what an agent reported, and how it ends.

A wait that stays too long costs the user a click; one that disappears too early hides a blocked agent. So a wait
ends only on evidence that the user wrote to the session. It never says what the user decided.
"""

from __future__ import annotations

import sqlite3
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from .titles import last_entries, one_line

MAX_QUESTION = 200
USER_WROTE_HEADER = "X-Agent-Bus-User-Wrote"
_RECENT_SECONDS = 86400.0
_WAKE_PREFIX = "[agent-bus]"  # every prompt that the bus sends to a session begins with it

# `messages.awaiting_user`: the reply waits for the user, or did
WAITS = 1
WAITED = 2


# On the machine of the session


def seconds_since_user_wrote(client_type: str, event: str, payload: dict[str, Any]) -> float | None:
    """Return how long ago the user wrote to this session, or None without evidence.

    The hook of a new prompt also runs for wake-ups and for turns that the client starts by itself.
    """
    if client_type == "claude":
        try:
            return _claude(payload)
        except Exception:  # the file belongs to Claude Code and can change: no evidence
            return None
    prompt = payload.get("prompt")
    submitted = (client_type == "codex" and event == "UserPromptSubmit") or (
        client_type in ("copilot-cli", "copilot-vscode") and event == "userPromptSubmitted"
    )
    if submitted and isinstance(prompt, str) and prompt.strip() and not prompt.lstrip().startswith(_WAKE_PREFIX):
        return 0.0
    return None


def _claude(payload: dict[str, Any]) -> float | None:
    """Claude Code writes the origin of each prompt in the file of the conversation."""
    for entry in last_entries(Path(payload["transcript_path"]), '"human"'):
        if entry.get("type") != "user" or (entry.get("origin") or {}).get("kind") != "human":
            continue
        content = entry["message"]["content"]
        text = content if isinstance(content, str) else " ".join(str(part.get("text", "")) for part in content)
        if text.lstrip().startswith(_WAKE_PREFIX):
            continue
        return max(0.0, time.time() - datetime.fromisoformat(entry["timestamp"]).timestamp())
    return None


# On the server


def parse_seconds(value: str | None) -> float | None:
    try:
        seconds = float(value or "")
    except ValueError:
        return None
    return seconds if seconds >= 0 else None  # nor "nan"


def report(conn: sqlite3.Connection, session_key: str, question: str, now: float) -> None:
    """Store the question that blocks a session, in place of the previous one."""
    question = one_line(question, MAX_QUESTION)
    if not question:
        raise ValueError("question is required: what must the user decide?")
    known = conn.execute("SELECT question FROM user_waits WHERE session_key = ?", (session_key,)).fetchone()
    if known is None or known["question"] != question:
        conn.execute(
            "INSERT OR REPLACE INTO user_waits (session_key, question, created_at) VALUES (?, ?, ?)",
            (session_key, question, now),
        )


def end(conn: sqlite3.Connection, session_key: str) -> None:
    conn.execute("DELETE FROM user_waits WHERE session_key = ?", (session_key,))


def user_wrote(conn: sqlite3.Connection, session_key: str, at: float) -> None:
    """End what this session was waiting for when the user wrote to it."""
    conn.execute("DELETE FROM user_waits WHERE session_key = ? AND created_at < ?", (session_key, at))
    conn.execute(
        "UPDATE messages SET awaiting_user = ? WHERE awaiting_user = ? AND from_key = ? AND created_at < ?",
        (WAITED, WAITS, session_key, at),
    )


def hide(conn: sqlite3.Connection, wait: int | None, reply: int | None) -> None:
    """Stop showing a wait to the user. This says nothing about their decision, and no agent is told."""
    if wait is not None:
        conn.execute("DELETE FROM user_waits WHERE id = ?", (wait,))
    if reply is not None:
        conn.execute("UPDATE messages SET awaiting_user = ? WHERE id = ? AND awaiting_user = ?", (WAITED, reply, WAITS))


def blocked_sessions(conn: sqlite3.Connection, now: float) -> set[str]:
    """Return the keys of the sessions that wait for their user, as the other agents see them."""
    rows = conn.execute(
        """
        SELECT session_key FROM user_waits WHERE created_at >= :since
        UNION
        SELECT r.from_key FROM messages r JOIN messages m ON m.id = r.reply_to
        WHERE r.awaiting_user = :waits AND r.created_at >= :since AND m.closed_at IS NULL AND NOT EXISTS (
            SELECT 1 FROM messages n WHERE n.reply_to = r.reply_to AND n.from_key = r.from_key AND n.id > r.id
        )
        """,
        {"since": now - _RECENT_SECONDS, "waits": WAITS},
    )
    return {str(row[0]) for row in rows}


def shown(conn: sqlite3.Connection, now: float) -> list[dict[str, Any]]:
    """Return the waits for the page, oldest first, under the last name that each session used."""
    rows = conn.execute(
        """
        SELECT w.*, (SELECT agent_id FROM agents a WHERE a.session_key = w.session_key
                     ORDER BY last_seen DESC, registered_at DESC LIMIT 1) AS agent_id
        FROM user_waits w ORDER BY created_at, id
        """
    )
    return [
        {
            "id": row["id"],
            "agent": row["agent_id"] or row["session_key"],
            "question": row["question"],
            "created_at": row["created_at"],
            "older": row["created_at"] < now - _RECENT_SECONDS,
        }
        for row in rows
    ]
