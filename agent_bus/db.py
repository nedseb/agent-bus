"""SQLite storage backend (WAL mode) for agent-bus."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path
from typing import Any

from . import topics, user_waits
from .requests import EXPECTS, message_status, record_author, sessions_awaiting_user
from .session_state import ONLINE_SECONDS, SessionState, load_metadata
from .titles import clean_title
from .user import USER, is_user


def _session_id(raw_metadata: str | None) -> str:
    return str(load_metadata(raw_metadata).get("session_id") or "")


# Already read, or reserved by a wake-up in progress, by the session `:key` using the name `:agent`.
# A direct message has a single reader. A topic message is tracked per session only, because a name may
# have belonged to another session that received it too. A question that the user closed is no longer for anyone.
_TAKEN = """(EXISTS (
    SELECT 1 FROM message_reads o
    WHERE o.message_id = m.id
      AND (o.session_key = :key OR m.to_key != '' OR (o.agent_id = :agent AND m.to_agent = 'all'))
      AND (o.state = 'read' OR o.expires_at > :now)
) OR (m.from_key = 'user' AND m.closed_at IS NOT NULL))"""


# A direct message for the session `:key` using the name `:agent`. The name alone is enough only when nobody had it
# when the message was sent: another session may have had it since.
_FOR_SESSION = "(m.to_key = :key OR (m.to_agent = :agent AND m.to_key = :agent))"


class NameTaken(ValueError):
    """Another session took this name while the one that had chosen it was away."""


def _normalize_target(to_agent: str) -> str:
    """Return an agent_id, 'all', or '#topic' with the canonical topic name."""
    target = to_agent.strip()
    if target in ("*", "all", "@all"):
        return "all"
    if is_user(target):
        return USER
    return f"#{topics.normalize_topic(target)}" if target.startswith("#") else target


class AgentBusDB:
    """Thread-safe SQLite store for agents, messages, and per-agent read receipts."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path).expanduser()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """Yield a connection, commit (or roll back on error), then always close it.

        `with sqlite3.connect(...)` only ends the transaction: without close(), every request
        leaks file descriptors until the server can no longer open the database.
        """
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA busy_timeout=5000")
            with conn:
                yield conn
        finally:
            conn.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        with self._lock, self._connect() as conn:
            yield conn

    def reading(self) -> AbstractContextManager[sqlite3.Connection]:
        """A connection for reading only: in WAL mode it neither waits for writers nor holds them up."""
        return self._connect()

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS agents (
                    agent_id TEXT PRIMARY KEY,
                    client_type TEXT NOT NULL DEFAULT 'unknown',
                    hostname TEXT NOT NULL DEFAULT '',
                    repo TEXT NOT NULL DEFAULT '',
                    task TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'active',
                    metadata TEXT NOT NULL DEFAULT '{}',
                    registered_at REAL NOT NULL,
                    last_seen REAL NOT NULL,
                    session_key TEXT NOT NULL DEFAULT ''
                );

                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    from_agent TEXT NOT NULL,
                    to_agent TEXT NOT NULL,
                    subject TEXT NOT NULL DEFAULT '',
                    body TEXT NOT NULL,
                    reply_to INTEGER,
                    wake INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL,
                    topic TEXT NOT NULL DEFAULT '',
                    expects_reply TEXT NOT NULL DEFAULT '',  -- '' | one | everyone
                    awaiting_user INTEGER NOT NULL DEFAULT 0,
                    closed_at REAL,
                    from_key TEXT NOT NULL DEFAULT '',       -- session of the sender
                    to_key TEXT NOT NULL DEFAULT ''          -- session of the recipient, for a direct message
                );

                CREATE INDEX IF NOT EXISTS idx_messages_to_created
                    ON messages(to_agent, created_at);

                CREATE TABLE IF NOT EXISTS message_reads (
                    message_id INTEGER NOT NULL,
                    agent_id TEXT NOT NULL,
                    read_at REAL NOT NULL,
                    state TEXT NOT NULL DEFAULT 'read',
                    expires_at REAL,
                    session_key TEXT NOT NULL DEFAULT '',
                    PRIMARY KEY (message_id, agent_id),
                    FOREIGN KEY (message_id) REFERENCES messages(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS wake_notes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    agent_id TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    delivered INTEGER NOT NULL DEFAULT 0
                );

                CREATE TABLE IF NOT EXISTS topics (
                    name TEXT PRIMARY KEY,
                    created_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS topic_members (
                    session_key TEXT NOT NULL,
                    topic TEXT NOT NULL,
                    state TEXT NOT NULL,   -- member | left
                    set_by TEXT NOT NULL,  -- folder | agent | user
                    updated_at REAL NOT NULL,
                    PRIMARY KEY (session_key, topic)
                );

                -- Sessions a message to a topic or to 'all' was sent to, fixed when it is sent
                CREATE TABLE IF NOT EXISTS message_recipients (
                    message_id INTEGER NOT NULL,
                    session_key TEXT NOT NULL,
                    agent_id TEXT NOT NULL,
                    wake INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (message_id, session_key),
                    FOREIGN KEY (message_id) REFERENCES messages(id) ON DELETE CASCADE
                );

                -- Topic messages sent during a long absence, until the session is told about them
                CREATE TABLE IF NOT EXISTS missed_notices (
                    session_key TEXT NOT NULL,
                    topic TEXT NOT NULL,
                    missed INTEGER NOT NULL,
                    PRIMARY KEY (session_key, topic)
                );

                -- Titles of conversations, for the web page only
                CREATE TABLE IF NOT EXISTS session_titles (
                    session_key TEXT PRIMARY KEY,
                    title TEXT NOT NULL
                );

                -- Decisions of the user that block a session, one per session
                CREATE TABLE IF NOT EXISTS user_waits (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_key TEXT NOT NULL UNIQUE,
                    agent_id TEXT NOT NULL,  -- its name then, if it has none any more
                    question TEXT NOT NULL,
                    created_at REAL NOT NULL
                );

                -- Browsers signed in to the web page: only a hash of their secret is kept
                CREATE TABLE IF NOT EXISTS web_sessions (
                    secret_hash TEXT PRIMARY KEY,
                    created_at REAL NOT NULL,
                    expires_at REAL NOT NULL
                );

                -- Messages the user saw on the web page, whoever they are for. Not a read receipt.
                CREATE TABLE IF NOT EXISTS user_seen (
                    message_id INTEGER PRIMARY KEY,
                    seen_at REAL NOT NULL
                );

                CREATE INDEX IF NOT EXISTS idx_recipients_session
                    ON message_recipients(session_key, message_id);
                """
            )
            # Safe migrations for existing databases
            msg_cols = {row["name"] for row in conn.execute("PRAGMA table_info(messages)").fetchall()}
            if "wake" not in msg_cols:
                conn.execute("ALTER TABLE messages ADD COLUMN wake INTEGER NOT NULL DEFAULT 0")
            read_cols = {row["name"] for row in conn.execute("PRAGMA table_info(message_reads)").fetchall()}
            if "state" not in read_cols:
                conn.execute("ALTER TABLE message_reads ADD COLUMN state TEXT NOT NULL DEFAULT 'read'")
            if "expires_at" not in read_cols:
                conn.execute("ALTER TABLE message_reads ADD COLUMN expires_at REAL")
            for column, definition in (
                ("topic", "TEXT NOT NULL DEFAULT ''"),
                ("expects_reply", "TEXT NOT NULL DEFAULT ''"),
                ("awaiting_user", "INTEGER NOT NULL DEFAULT 0"),
                ("closed_at", "REAL"),
                ("from_key", "TEXT NOT NULL DEFAULT ''"),
                ("to_key", "TEXT NOT NULL DEFAULT ''"),
            ):
                if column not in msg_cols:
                    conn.execute(f"ALTER TABLE messages ADD COLUMN {column} {definition}")
            agent_cols = {row["name"] for row in conn.execute("PRAGMA table_info(agents)").fetchall()}
            if "session_key" not in agent_cols:
                conn.execute("ALTER TABLE agents ADD COLUMN session_key TEXT NOT NULL DEFAULT ''")
            for row in conn.execute("SELECT agent_id, metadata FROM agents WHERE session_key = ''").fetchall():
                conn.execute(
                    "UPDATE agents SET session_key = ? WHERE agent_id = ?",
                    (_session_id(row["metadata"]) or row["agent_id"], row["agent_id"]),
                )
            if "session_key" not in read_cols:
                conn.execute("ALTER TABLE message_reads ADD COLUMN session_key TEXT NOT NULL DEFAULT ''")
                conn.execute(
                    """
                    UPDATE message_reads SET session_key = COALESCE(
                        (SELECT session_key FROM agents a WHERE a.agent_id = message_reads.agent_id), agent_id
                    )
                    """
                )
            if "to_key" not in msg_cols:
                # By name only: old messages must not reappear in sessions that were renamed long ago
                conn.execute("UPDATE messages SET to_key = to_agent WHERE to_agent != 'all'")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_messages_to_key ON messages(to_key)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_agents_session_key ON agents(session_key)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_messages_reply_to ON messages(reply_to)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_messages_topic ON messages(topic, created_at)")

    def register_agent(
        self,
        agent_id: str,
        client_type: str = "unknown",
        hostname: str = "",
        repo: str = "",
        task: str = "",
        status: str = "active",
        metadata: dict[str, Any] | None = None,
        previous_id: str = "",
    ) -> dict[str, Any]:
        """Register or update an agent. `previous_id` is the name this session used until now.

        Raise ValueError if the new name belongs to another session that was active in the last day.
        """
        now = time.time()
        with self._lock, self._connect() as conn:
            before = conn.execute("SELECT * FROM agents WHERE agent_id = ?", (agent_id,)).fetchone()
            previous = None
            if previous_id and previous_id != agent_id:
                previous = conn.execute("SELECT * FROM agents WHERE agent_id = ?", (previous_id,)).fetchone()
                if before is not None and before["session_key"] != (
                    previous["session_key"] if previous else previous_id
                ):
                    if SessionState.of(before, now).reachable:
                        raise ValueError(
                            f"The name `{agent_id}` is used by another active session. Choose another name."
                        )
                    self._free_name(conn, before)
                    before = None
            topics.note_absence(conn, agent_id if previous is None else previous_id, now)
            previous_session = _session_id(previous["metadata"]) if previous else ""
            if previous_session:
                known = metadata or (load_metadata(before["metadata"]) if before else {})
                metadata = {**known, "session_id": previous_session}
            meta_json = json.dumps(metadata or {}, ensure_ascii=False)
            conn.execute(
                """
                INSERT INTO agents (
                    agent_id, client_type, hostname, repo, task, status, metadata,
                    registered_at, last_seen
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(agent_id) DO UPDATE SET
                    client_type = CASE WHEN excluded.client_type != 'unknown' THEN excluded.client_type ELSE agents.client_type END,
                    hostname = CASE WHEN excluded.hostname != '' THEN excluded.hostname ELSE agents.hostname END,
                    repo = CASE WHEN excluded.repo != '' THEN excluded.repo ELSE agents.repo END,
                    task = CASE WHEN excluded.task != '' THEN excluded.task ELSE agents.task END,
                    status = excluded.status,
                    metadata = CASE WHEN excluded.metadata != '{}' THEN excluded.metadata ELSE agents.metadata END,
                    last_seen = excluded.last_seen
                """,
                (agent_id, client_type, hostname, repo, task, status, meta_json, now, now),
            )
            if previous_session:
                # Same session under a new name: what this name had before belongs to another session
                conn.execute("UPDATE agents SET session_key = ? WHERE agent_id = ?", (previous_session, agent_id))
            else:
                self._sync_session(conn, agent_id, before, repo if previous is None else "", now)
                if previous is not None:
                    key = topics.agent_key(conn, agent_id)
                    topics.change_key(conn, previous_id, previous["session_key"], key, known_session=False)
            topics.join_folder(conn, topics.agent_key(conn, agent_id), repo, now)
            row = conn.execute("SELECT * FROM agents WHERE agent_id = ?", (agent_id,)).fetchone()
            agent = self._row_to_agent(row, now)
            agent["topics"] = topics.member_topics(conn, row["session_key"])
        return agent

    @staticmethod
    def _is_of_another(conn: sqlite3.Connection, owner: sqlite3.Row, session_id: str) -> bool:
        """Tell whether a name belongs to another session than the one that chose it."""
        if owner["session_key"] != owner["agent_id"]:
            return bool(owner["session_key"] != session_id)
        # Its owner gave no identifier. It is this session before its first hook, unless the bus already knew it
        return topics.is_known(conn, session_id)

    @staticmethod
    def _free_name(conn: sqlite3.Connection, owner: sqlite3.Row) -> None:
        """Forget what the bus knew under the name of a session that is gone: another one takes this name."""
        name = owner["agent_id"]
        if owner["session_key"] == name:
            topics.retire_key(conn, name)
        conn.execute("DELETE FROM agents WHERE agent_id = ?", (name,))
        conn.execute("UPDATE wake_notes SET delivered = 1 WHERE agent_id = ?", (name,))

    @staticmethod
    def _sync_session(
        conn: sqlite3.Connection, agent_id: str, before: sqlite3.Row | None, repo: str, now: float
    ) -> None:
        """Update the session key after a write (`before` is the previous row), then place a new session."""
        row = conn.execute("SELECT metadata FROM agents WHERE agent_id = ?", (agent_id,)).fetchone()
        key = _session_id(row["metadata"]) or agent_id
        if before is None:
            conn.execute("UPDATE agents SET session_key = ? WHERE agent_id = ?", (key, agent_id))
            # Messages sent to this name before its first contact
            conn.execute("UPDATE messages SET to_key = ? WHERE to_key = ?", (key, agent_id))
        else:
            known = bool(_session_id(before["metadata"]))
            topics.change_key(conn, agent_id, before["session_key"], key, known_session=known)
        if repo:
            topics.join_folder(conn, key, repo, now)

    def touch_agent(
        self,
        agent_id: str,
        client_type: str = "unknown",
        hostname: str = "",
        repo: str = "",
        metadata_update: dict[str, Any] | None = None,
        status: str = "",
        title: str | None = None,
        user_wrote: float | None = None,
        chosen: bool = False,
    ) -> None:
        """Update last_seen (and optionally status/metadata/title) or auto-register on first contact.

        An empty `title` makes the bus forget the title of the session. `user_wrote` says how many seconds ago the
        user wrote to it: what it was waiting for then ends. `chosen` says that the session of `metadata_update` chose
        this name for itself only: raise NameTaken if another session has it now.
        """
        now = time.time()
        with self._lock, self._connect() as conn:
            row = conn.execute("SELECT * FROM agents WHERE agent_id = ?", (agent_id,)).fetchone()
            session_id = str((metadata_update or {}).get("session_id") or "")
            if chosen and session_id and row is not None and self._is_of_another(conn, row, session_id):
                if SessionState.of(row, now).reachable:
                    raise NameTaken(f"Another session took the name `{agent_id}`.")
                self._free_name(conn, row)
                row = None
            topics.note_absence(conn, agent_id, now)
            if row is None:
                meta_json = json.dumps(metadata_update or {}, ensure_ascii=False)
                conn.execute(
                    """
                    INSERT INTO agents (
                        agent_id, client_type, hostname, repo, task, status, metadata,
                        registered_at, last_seen
                    ) VALUES (?, ?, ?, ?, '', ?, ?, ?, ?)
                    """,
                    (
                        agent_id,
                        client_type,
                        hostname,
                        repo,
                        status or "active",
                        meta_json,
                        now,
                        now,
                    ),
                )
            else:
                meta_json = row["metadata"] or "{}"
                if metadata_update:
                    merged = load_metadata(meta_json)
                    merged.update({k: v for k, v in metadata_update.items() if v not in (None, "")})
                    meta_json = json.dumps(merged, ensure_ascii=False)
                conn.execute(
                    """
                    UPDATE agents
                    SET last_seen = ?,
                        client_type = CASE WHEN ? != 'unknown' THEN ? ELSE client_type END,
                        hostname = CASE WHEN ? != '' THEN ? ELSE hostname END,
                        repo = CASE WHEN ? != '' THEN ? ELSE repo END,
                        status = CASE WHEN ? != '' THEN ? ELSE status END,
                        metadata = ?
                    WHERE agent_id = ?
                    """,
                    (
                        now,
                        client_type,
                        client_type,
                        hostname,
                        hostname,
                        repo,
                        repo,
                        status,
                        status,
                        meta_json,
                        agent_id,
                    ),
                )
            self._sync_session(conn, agent_id, row, repo, now)
            if user_wrote is not None:
                user_waits.user_wrote(conn, topics.agent_key(conn, agent_id), now - user_wrote)
            if title is not None:
                key = topics.agent_key(conn, agent_id)
                if title := clean_title(title):
                    conn.execute(
                        "INSERT OR REPLACE INTO session_titles (session_key, title) VALUES (?, ?)", (key, title)
                    )
                else:
                    conn.execute("DELETE FROM session_titles WHERE session_key = ?", (key,))

    def set_user_wait(self, agent_id: str, question: str) -> None:
        """Report the decision of its user that blocks a known session, or end the report with an empty question."""
        with self._lock, self._connect() as conn:
            key = topics.agent_key(conn, agent_id)
            if question:
                user_waits.report(conn, key, agent_id, question, time.time())
            else:
                user_waits.end(conn, key)

    def list_agents(self, online_only: bool = False) -> list[dict[str, Any]]:
        now = time.time()
        with self._lock, self._connect() as conn:
            rows = conn.execute("SELECT * FROM agents ORDER BY last_seen DESC").fetchall()
            blocked = user_waits.reporting_sessions(conn, now) | sessions_awaiting_user(conn, now)
            agents = [
                {
                    **self._row_to_agent(r, now),
                    "topics": topics.member_topics(conn, r["session_key"]),
                    "waits_for_user": r["session_key"] in blocked,
                }
                for r in rows
            ]
        if online_only:
            agents = [a for a in agents if a["online"]]
        return agents

    def list_topics(self) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            return topics.list_topics(conn, time.time())

    def join_topic(self, agent_id: str, topic: str, create: bool = False) -> list[str]:
        """Follow a topic and return those now followed; raise UnknownTopic unless it exists or `create` is set."""
        with self._lock, self._connect() as conn:
            key = topics.agent_key(conn, agent_id)
            topics.join(conn, key, topic, create, time.time())
            return topics.member_topics(conn, key)

    def leave_topic(self, agent_id: str, topic: str) -> list[str]:
        with self._lock, self._connect() as conn:
            key = topics.agent_key(conn, agent_id)
            topics.leave(conn, key, topic, time.time())
            return topics.member_topics(conn, key)

    def set_topic_by_user(self, agent_id: str, topic: str, member: bool | None) -> list[str]:
        """Place (True) or remove (False) a session for the user; None lets the agent decide again."""
        with self._lock, self._connect() as conn:
            key = topics.agent_key(conn, agent_id)
            topics.set_by_user(conn, key, topic, member, time.time())
            return topics.member_topics(conn, key)

    def check_recipient_warning(self, to_agent: str, from_agent: str = "") -> str:
        """Return a warning if `to_agent` is unknown or stale (and suggest active session IDs).

        Invalid and unknown topics are left to `send_message`, which refuses them.
        """
        now = time.time()
        try:
            target = _normalize_target(to_agent)
        except ValueError:
            return ""
        if target == "all":
            return ""
        if target == USER:
            with self.reading() as conn:
                if conn.execute("SELECT 1 FROM web_sessions WHERE expires_at >= ?", (now,)).fetchone():
                    return ""
            return "No browser is signed in to the web page: the user may not see this. Ask in your own window."
        if target.startswith("#"):
            with self._lock, self._connect() as conn:
                try:
                    topics.require_topic(conn, target)
                except topics.UnknownTopic:
                    return ""
                if topics.recipients(conn, target, topics.agent_key(conn, from_agent), now):
                    return ""
            return f"Nobody is active in {target}: no session will receive this message."
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM agents WHERE agent_id = ?",
                (target,),
            ).fetchone()
            # Look for active session-scoped agents sharing this prefix (e.g. claude@host:1a2b3c4d)
            prefix_rows = conn.execute(
                "SELECT * FROM agents WHERE agent_id LIKE ? ORDER BY last_seen DESC LIMIT 5",
                (f"{target}:%",),
            ).fetchall()
        online_suggestions = [r["agent_id"] for r in prefix_rows if SessionState.of(r, now).online]
        if row is None:
            if online_suggestions:
                return f"Recipient `{target}` is not registered; active session(s) with this prefix: " + ", ".join(
                    f"`{s}`" for s in online_suggestions
                )
            return f"Recipient `{target}` is not registered on the bus yet."

        state = SessionState.of(row, now)
        if not state.online or (online_suggestions and state.status == "active"):
            if online_suggestions:
                return f"Recipient `{target}` appears stale/legacy; active session(s) with this prefix: " + ", ".join(
                    f"`{s}`" for s in online_suggestions
                )
            if not state.online:
                return f"Recipient `{target}` is currently offline (last seen > 15 min ago)."
        return ""

    def send_message(
        self,
        from_agent: str,
        to_agent: str,
        body: str,
        subject: str = "",
        reply_to: int | None = None,
        wake: bool = False,
        topic: str = "",
        expects_reply: str = "",
        awaiting_user: bool = False,
        wake_idle: bool = False,
    ) -> dict[str, Any]:
        """Store a message for an agent, for a topic (`#name`) or for everyone (`all`).

        `expects_reply` makes it a request: 'one' (one reply is enough) or 'everyone'. `awaiting_user`
        marks a reply that does not answer yet, because its author waits for the user's approval.
        `wake_idle` wakes the idle recipients of a topic or of 'all': it is for the user, never for agents.
        """
        now = time.time()
        target = _normalize_target(to_agent)
        is_group = target == "all" or target.startswith("#")
        if wake and is_group:
            raise ValueError("wake=true is not allowed for topics and broadcasts ('all'); specify a target agent_id.")
        if wake_idle and not is_group:
            raise ValueError("wake_idle is for topics and 'all'; use wake for a single agent.")
        if expects_reply not in EXPECTS:
            raise ValueError("expects_reply must be 'one' or 'everyone' (or empty).")
        if expects_reply and not is_group:
            expects_reply = "one"
        if awaiting_user and reply_to is None:
            raise ValueError("awaiting_user needs reply_to.")
        wake_flag = 1 if wake else 0
        with self._lock, self._connect() as conn:
            if is_group and target != "all":
                topics.require_topic(conn, target)
            sender_key = topics.agent_key(conn, from_agent)
            filed_under = topics.message_topic(conn, topic, reply_to, sender_key, target)
            cur = conn.execute(
                """
                INSERT INTO messages (
                    from_agent, to_agent, subject, body, reply_to, wake, created_at,
                    topic, expects_reply, awaiting_user, from_key, to_key
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    from_agent,
                    target,
                    subject,
                    body,
                    reply_to,
                    wake_flag,
                    now,
                    filed_under,
                    expects_reply,
                    int(awaiting_user),
                    sender_key,
                    "" if is_group else topics.agent_key(conn, target),
                ),
            )
            msg_id = cur.lastrowid or 0
            if is_group:
                topics.snapshot_recipients(conn, msg_id, target, sender_key, now)
            record_author(conn, msg_id)
            if from_agent == USER:
                conn.executemany(
                    "INSERT OR IGNORE INTO user_seen (message_id, seen_at) VALUES (?, ?)",
                    [(seen, now) for seen in (msg_id, reply_to) if seen is not None],
                )
            if wake_idle:
                conn.executemany(
                    "UPDATE message_recipients SET wake = 1 WHERE message_id = ? AND agent_id = ?",
                    [(msg_id, name) for name in topics.wakeable(conn, target, sender_key, now)],
                )
            row = conn.execute("SELECT * FROM messages WHERE id = ?", (msg_id,)).fetchone()
        return self._row_to_message(row)

    def close_request(self, message_id: int) -> bool:
        """Stop waiting for replies to a request. Return False if there is no such request."""
        with self._lock, self._connect() as conn:
            cur = conn.execute(
                "UPDATE messages SET closed_at = ? WHERE id = ? AND expects_reply != ''", (time.time(), message_id)
            )
            return cur.rowcount > 0

    def fetch_wake_pending(
        self,
        hostname: str,
        grace_seconds: float = 5.0,
        client_type: str | None = None,
        busy_ttl_seconds: float = ONLINE_SECONDS,
        max_idle_age_seconds: float = 86400.0,
    ) -> list[dict[str, Any]]:
        """Return the unread, unclaimed messages that must wake idle (or stale-busy) agents on `hostname`.

        Safeguards:
        - Wakes on direct messages sent with wake=1, and on group messages only for the recipients
          marked when the user sent them (`wake_idle`). A session is woken under its latest name only.
        - Never wakes sessions older than `max_idle_age_seconds` (default 24h).
        - Targets `status='idle'` (after `grace_seconds`) or `status='busy'` (after `busy_ttl_seconds`).
        """
        now = time.time()
        idle_cutoff = now - max(0.0, grace_seconds)
        with self._lock, self._connect() as conn:
            agent_rows = conn.execute(
                "SELECT * FROM agents WHERE hostname = ? AND (? = '' OR client_type = ?)",
                (hostname, client_type or "", client_type),
            ).fetchall()
            names = topics.current_names(conn, now)
            results: list[dict[str, Any]] = []
            for arow in agent_rows:
                if not SessionState.of(arow, now).wake_due(
                    max(0.0, grace_seconds), max(0.0, busy_ttl_seconds), max(0.0, max_idle_age_seconds)
                ):
                    continue
                aid = arow["agent_id"]
                key = arow["session_key"]
                if names.get(key, aid) != aid:
                    continue  # this session now uses another name
                msg_rows = conn.execute(
                    f"""
                    SELECT m.* FROM messages m
                    WHERE NOT {_TAKEN}
                      AND m.created_at <= :idle_cutoff
                      AND (
                          (m.wake = 1 AND {_FOR_SESSION})
                          OR m.id IN (SELECT message_id FROM message_recipients WHERE session_key = :key AND wake = 1)
                      )
                    ORDER BY m.id ASC
                    LIMIT 20
                    """,
                    {"agent": aid, "key": key, "now": now, "idle_cutoff": idle_cutoff},
                ).fetchall()
                if msg_rows:
                    results.append(
                        {
                            "agent": self._row_to_agent(arow, now),
                            "messages": [self._row_to_message(m) for m in msg_rows],
                        }
                    )
        return results

    def claim_messages(
        self,
        agent_id: str,
        message_ids: list[int],
        ttl_seconds: float = 180.0,
    ) -> tuple[float, list[int]]:
        """Reserve messages for one wake daemon; returns the claim time and the ids actually reserved.

        A message that is already read, or reserved by a claim that has not expired, is left out.
        """
        now = time.time()
        expires = now + max(1.0, ttl_seconds)
        claimed: list[int] = []
        with self._lock, self._connect() as conn:
            key = topics.agent_key(conn, agent_id)
            for mid in message_ids:
                cur = conn.execute(
                    """
                    INSERT INTO message_reads (message_id, agent_id, read_at, state, expires_at, session_key)
                    VALUES (?, ?, ?, 'claimed', ?, ?)
                    ON CONFLICT(message_id, agent_id) DO UPDATE SET
                        read_at = excluded.read_at,
                        session_key = excluded.session_key,
                        expires_at = excluded.expires_at
                    WHERE message_reads.state = 'claimed' AND message_reads.expires_at <= excluded.read_at
                    """,
                    (int(mid), agent_id, now, expires, key),
                )
                if cur.rowcount > 0:
                    claimed.append(int(mid))
        return now, claimed

    def release_claims(
        self,
        agent_id: str,
        message_ids: list[int],
        only_if_no_reply_since: float | None = None,
    ) -> dict[str, Any]:
        """Release claimed messages back to unread, except those the agent has already answered.

        An answer is a message that replies to this one (`reply_to`), or, without `reply_to`, a message
        to the same sender.
        """
        answered: list[int] = []
        now = time.time()
        with self._lock, self._connect() as conn:
            if only_if_no_reply_since is not None:
                for mid in message_ids:
                    row = conn.execute(
                        """
                        SELECT 1 FROM messages m
                        JOIN messages r ON r.from_agent = ? AND r.created_at >= ?
                            AND (r.reply_to = m.id OR (r.reply_to IS NULL AND r.to_agent = m.from_agent))
                        WHERE m.id = ? LIMIT 1
                        """,
                        (agent_id, only_if_no_reply_since, int(mid)),
                    ).fetchone()
                    if row is not None:
                        answered.append(int(mid))
                conn.executemany(
                    """
                    UPDATE message_reads SET read_at = ?, state = 'read', expires_at = NULL
                    WHERE message_id = ? AND agent_id = ?
                    """,
                    [(now, mid, agent_id) for mid in answered],
                )
            released = 0
            for mid in message_ids:
                released += conn.execute(
                    "DELETE FROM message_reads WHERE message_id = ? AND agent_id = ? AND state = 'claimed'",
                    (int(mid), agent_id),
                ).rowcount
        return {"released": released, "promoted_to_read": len(answered), "promoted_ids": answered}

    def mark_read(self, agent_id: str, message_ids: list[int]) -> int:
        if not message_ids:
            return 0
        now = time.time()
        with self._lock, self._connect() as conn:
            self._write_reads(conn, agent_id, [int(mid) for mid in message_ids], now)
        return len(message_ids)

    def mark_reserved_read(self, agent_id: str, message_ids: list[int]) -> int:
        """Mark as read the messages that a wake-up reserved for this session, under any of its names."""
        now = time.time()
        with self._lock, self._connect() as conn:
            key = topics.agent_key(conn, agent_id)
            return sum(
                conn.execute(
                    """
                    UPDATE message_reads SET state = 'read', read_at = ?, expires_at = NULL
                    WHERE message_id = ? AND session_key = ? AND state = 'claimed'
                    """,
                    (now, mid, key),
                ).rowcount
                for mid in message_ids
            )

    @staticmethod
    def _write_reads(conn: sqlite3.Connection, agent_id: str, message_ids: list[int], now: float) -> None:
        key = topics.agent_key(conn, agent_id)
        conn.executemany(
            """
            INSERT INTO message_reads (message_id, agent_id, read_at, state, expires_at, session_key)
            VALUES (?, ?, ?, 'read', NULL, ?)
            ON CONFLICT(message_id, agent_id) DO UPDATE SET
                read_at = excluded.read_at,
                session_key = excluded.session_key,
                state = 'read',
                expires_at = NULL
            """,
            [(mid, agent_id, now, key) for mid in message_ids],
        )

    def record_wake_note(
        self,
        agent_id: str,
        handled_messages: list[dict[str, Any]],
        since_ts: float,
    ) -> dict[str, Any]:
        """Record a summary of a background wake turn so the interactive session is notified next turn."""
        now = time.time()
        with self._lock, self._connect() as conn:
            replies = conn.execute(
                "SELECT id, to_agent, subject, body FROM messages WHERE from_agent = ? AND created_at >= ? ORDER BY id ASC",
                (agent_id, since_ts),
            ).fetchall()
            parts = []
            handled_desc = ", ".join(f"#{m['id']} from `{m['from_agent']}`" for m in handled_messages)
            parts.append(f"Messages handled in the background: {handled_desc}.")
            if replies:
                for r in replies:
                    snippet = str(r["body"]).strip().replace("\n", " ")[:180]
                    parts.append(f'Reply sent #{r["id"]} -> `{r["to_agent"]}`: "{snippet}"')
            else:
                parts.append("No reply was sent on the bus during this wake-up.")
            summary = " ".join(parts)
            cur = conn.execute(
                "INSERT INTO wake_notes (agent_id, summary, created_at, delivered) VALUES (?, ?, ?, 0)",
                (agent_id, summary, now),
            )
            return {"id": cur.lastrowid, "agent_id": agent_id, "summary": summary, "created_at": now}

    def fetch_wake_notes(self, agent_id: str, mark_delivered: bool = True) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM wake_notes WHERE agent_id = ? AND delivered = 0 ORDER BY id ASC LIMIT 10",
                (agent_id,),
            ).fetchall()
            if mark_delivered and rows:
                conn.executemany(
                    "UPDATE wake_notes SET delivered = 1 WHERE id = ?",
                    [(r["id"],) for r in rows],
                )
        return [
            {
                "id": r["id"],
                "agent_id": r["agent_id"],
                "summary": r["summary"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    def fetch_inbox(
        self,
        agent_id: str,
        mark_read: bool = True,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        now = time.time()
        with self._lock, self._connect() as conn:
            arow = conn.execute("SELECT registered_at FROM agents WHERE agent_id = ?", (agent_id,)).fetchone()
            registered_at = float(arow["registered_at"]) if arow else 0.0
            rows = conn.execute(
                f"""
                SELECT m.* FROM messages m
                WHERE NOT {_TAKEN}
                  AND (
                      {_FOR_SESSION}
                      OR (m.to_agent = 'all' AND m.from_agent != :agent AND m.created_at >= :registered_at)
                      OR m.id IN (SELECT message_id FROM message_recipients WHERE session_key = :key)
                  )
                ORDER BY m.id ASC
                LIMIT :limit
                """,
                {
                    "agent": agent_id,
                    "key": topics.agent_key(conn, agent_id),
                    "now": now,
                    "registered_at": registered_at,
                    "limit": limit,
                },
            ).fetchall()
            if mark_read and rows:
                self._write_reads(conn, agent_id, [r["id"] for r in rows], now)

        return [self._row_to_message(r) for r in rows]

    def take_missed(self, agent_id: str, keep: bool = False) -> dict[str, int]:
        """Return how many messages of each topic were sent while this session was away, only once."""
        with self._lock, self._connect() as conn:
            return topics.take_missed(conn, topics.agent_key(conn, agent_id), keep)

    def list_messages(
        self,
        agent_id: str | None = None,
        limit: int = 30,
        topic: str = "",
    ) -> list[dict[str, Any]]:
        """Return recent messages, oldest first.

        With `agent_id`: those it sent or received. With `topic`: those filed under it. With both:
        the announcements of the topic, and the direct messages of this agent.
        """
        where: list[str] = []
        with self._lock, self._connect() as conn:
            params: dict[str, Any] = {"agent": agent_id or "", "limit": limit}
            params["key"] = topics.agent_key(conn, agent_id) if agent_id else ""
            if topic:
                params["topic"] = topics.normalize_topic(topic)
                where.append("m.topic = :topic")
            if agent_id:
                group = (
                    "m.to_agent LIKE '#%'"
                    if topic
                    else "m.id IN (SELECT message_id FROM message_recipients WHERE session_key = :key)"
                )
                # Before its registration, the name may have been the one of another session
                sent = "m.from_key = :key OR (m.from_agent = :agent AND m.created_at >= :registered_at)"
                where.append(f"({_FOR_SESSION} OR {sent} OR m.to_agent = 'all' OR {group})")
                row = conn.execute("SELECT registered_at FROM agents WHERE agent_id = ?", (agent_id,)).fetchone()
                params["registered_at"] = row["registered_at"] if row else 0.0
            rows = conn.execute(
                f"""
                SELECT m.*, EXISTS (
                    SELECT 1 FROM message_reads r
                    WHERE r.message_id = m.id AND (r.agent_id = :agent OR r.session_key = :key)
                ) AS is_read
                FROM messages m
                {"WHERE " + " AND ".join(where) if where else ""}
                ORDER BY m.id DESC
                LIMIT :limit
                """,
                params,
            ).fetchall()
            return [
                {**self._row_to_message(r), "read": bool(r["is_read"]), "status": message_status(conn, r)}
                for r in reversed(rows)
            ]

    @staticmethod
    def _row_to_agent(row: sqlite3.Row, now: float) -> dict[str, Any]:
        state = SessionState.of(row, now)
        return {
            "agent_id": row["agent_id"],
            "client_type": row["client_type"],
            "hostname": row["hostname"],
            "repo": row["repo"],
            "task": row["task"],
            "status": row["status"],
            "metadata": load_metadata(row["metadata"]),
            "registered_at": row["registered_at"],
            "last_seen": row["last_seen"],
            "state": state.activity,
            "online": state.online,
            "watching": state.watching,
        }

    @staticmethod
    def _row_to_message(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "from_agent": row["from_agent"],
            "to_agent": row["to_agent"],
            "subject": row["subject"],
            "body": row["body"],
            "reply_to": row["reply_to"],
            "wake": bool(row["wake"]),
            "created_at": row["created_at"],
            "topic": row["topic"],
            "expects_reply": row["expects_reply"],
            "awaiting_user": row["awaiting_user"] == user_waits.WAITS,
        }
