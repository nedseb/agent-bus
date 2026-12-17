"""SQLite storage backend (WAL mode) for agent-bus."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from collections import Counter
from collections.abc import Callable, Collection, Iterator
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path
from typing import Any

from . import address, lifetime, presence, topics, user_waits
from .lifetime import EXPECTS
from .session_state import ONLINE_SECONDS, SessionState, load_metadata
from .titles import clean_title
from .user import USER, is_user


def _session_id(raw_metadata: str | None) -> str:
    return str(load_metadata(raw_metadata).get("session_id") or "")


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

    def __init__(self, db_path: str | Path, clock: Callable[[], float] = time.time) -> None:
        """`clock` gives the time in seconds: the bus's server, its page and its rules read it through the base."""
        self.clock = clock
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
                    to_key TEXT NOT NULL DEFAULT '',         -- session of the recipient, for a direct message
                    conversation INTEGER NOT NULL DEFAULT 0, -- its first message
                    told INTEGER NOT NULL DEFAULT 0          -- its sender knows that it was archived
                );

                CREATE TABLE IF NOT EXISTS conversations (
                    id INTEGER PRIMARY KEY,
                    last_at REAL NOT NULL,                   -- last message
                    answered_at REAL NOT NULL DEFAULT 0,     -- last time that the user answered a session that waited
                    reopened_by INTEGER NOT NULL DEFAULT 0   -- the messages before this one are no longer delivered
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
                CREATE TABLE IF NOT EXISTS message_absent (
                    message_id INTEGER NOT NULL,
                    session_key TEXT NOT NULL,
                    PRIMARY KEY (message_id, session_key),
                    FOREIGN KEY (message_id) REFERENCES messages(id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS message_recipients (
                    message_id INTEGER NOT NULL,
                    session_key TEXT NOT NULL,
                    agent_id TEXT NOT NULL,
                    wake INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY (message_id, session_key),
                    FOREIGN KEY (message_id) REFERENCES messages(id) ON DELETE CASCADE
                );

                -- Reminders of questions of the user, one per question and session, each a delivery of its own.
                -- `expires_at` is set while a wake-up has claimed it.
                CREATE TABLE IF NOT EXISTS message_reminders (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    message_id INTEGER NOT NULL,
                    session_key TEXT NOT NULL,
                    wake INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL,
                    expires_at REAL,
                    UNIQUE (message_id, session_key),
                    FOREIGN KEY (message_id) REFERENCES messages(id) ON DELETE CASCADE
                );

                -- Topic messages sent during a long absence, until the session is told about them
                CREATE TABLE IF NOT EXISTS missed_notices (
                    session_key TEXT NOT NULL,
                    topic TEXT NOT NULL,
                    missed INTEGER NOT NULL,
                    PRIMARY KEY (session_key, topic)
                );

                -- Topics where the user placed a session or removed it, until the session is told
                CREATE TABLE IF NOT EXISTS topic_notices (
                    session_key TEXT NOT NULL,
                    topic TEXT NOT NULL,
                    member INTEGER NOT NULL,
                    PRIMARY KEY (session_key, topic)
                );

                -- Titles of conversations
                CREATE TABLE IF NOT EXISTS session_titles (
                    session_key TEXT PRIMARY KEY,
                    title TEXT NOT NULL
                );

                -- Signs of life of the processes of clients: machine/client/process
                CREATE TABLE IF NOT EXISTS client_processes (
                    process TEXT PRIMARY KEY,
                    signed_at REAL NOT NULL
                );

                -- The conversations that a process had, with its last contact for each
                CREATE TABLE IF NOT EXISTS process_sessions (
                    process TEXT NOT NULL,
                    session_key TEXT NOT NULL,
                    linked_at REAL NOT NULL,
                    PRIMARY KEY (process, session_key)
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
                ("conversation", "INTEGER NOT NULL DEFAULT 0"),
                ("told", "INTEGER NOT NULL DEFAULT 0"),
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
            conn.execute("CREATE INDEX IF NOT EXISTS idx_messages_conversation ON messages(conversation)")
            address.give_addresses(conn)
            lifetime.file_existing(conn, self.clock())

    def register_agent(
        self,
        agent_id: str,
        client_type: str = "unknown",
        hostname: str = "",
        repo: str = "",
        task: str = "",
        status: str = "active",
        metadata: dict[str, Any] | None = None,
        process: str = "",
    ) -> dict[str, Any]:
        """Save the folder and the task of a session, and return what the bus knows of it."""
        now = self.clock()
        with self._lock, self._connect() as conn:
            name = self._touch(conn, now, agent_id, client_type, hostname, repo, metadata, status)
            if task:
                conn.execute("UPDATE agents SET task = ? WHERE agent_id = ?", (task, name))
            row = conn.execute("SELECT * FROM agents WHERE agent_id = ?", (name,)).fetchone()
            if process:
                presence.link(conn, process, row["session_key"], now)
            agent = self._row_to_agent(row, presence.read(conn, now))
            agent["topics"] = topics.member_topics(conn, row["session_key"])
        return agent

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
        process: str = "",
    ) -> str:
        """Record a contact, the first one included, and return the address of the session.

        The session is the one of `metadata_update["session_id"]`, or the one that the bus knows as `agent_id`. An
        empty `title` makes the bus forget the title of the session. `user_wrote` says how many seconds ago the
        user wrote to it: what it was waiting for then ends. `process` is the one of its client, if it is known.
        """
        now = self.clock()
        with self._lock, self._connect() as conn:
            name = self._touch(conn, now, agent_id, client_type, hostname, repo, metadata_update, status)
            key = topics.agent_key(conn, name)
            if process:
                presence.link(conn, process, key, now)
            if user_wrote is not None:
                with lifetime.answer_of_user(conn, key, now):
                    user_waits.user_wrote(conn, key, now - user_wrote)
            if title is not None:
                if title := clean_title(title):
                    conn.execute(
                        "INSERT OR REPLACE INTO session_titles (session_key, title) VALUES (?, ?)", (key, title)
                    )
                else:
                    conn.execute("DELETE FROM session_titles WHERE session_key = ?", (key,))
        return name

    def sign_of_life(self, process: str) -> None:
        """Record that a client runs. It is not a contact of its sessions."""
        with self._lock, self._connect() as conn:
            presence.sign(conn, process, self.clock())

    def link_session(self, process: str, session_id: str) -> None:
        """Record the conversation that a client shows, which the bus may not know yet."""
        with self._lock, self._connect() as conn:
            presence.link(conn, process, session_id, self.clock())

    def own_address(self, agent_id: str, session_id: str = "") -> str:
        """Return the address of a session that calls, without recording a contact."""
        with self.reading() as conn:
            return address.own_address(conn, agent_id, "", "", session_id)

    @staticmethod
    def _touch(
        conn: sqlite3.Connection,
        now: float,
        agent_id: str,
        client_type: str,
        hostname: str,
        repo: str,
        metadata: dict[str, Any] | None,
        status: str,
    ) -> str:
        given = {k: v for k, v in (metadata or {}).items() if v not in (None, "")}
        name = address.own_address(conn, agent_id, client_type, hostname, str(given.get("session_id") or ""))
        topics.note_absence(conn, name, now)
        before = conn.execute("SELECT * FROM agents WHERE agent_id = ?", (name,)).fetchone()
        merged = {**(load_metadata(before["metadata"]) if before else {}), **given}
        conn.execute(
            """
            INSERT INTO agents (
                agent_id, client_type, hostname, repo, status, metadata, registered_at, last_seen
            ) VALUES (:name, :client, :host, :repo, COALESCE(NULLIF(:status, ''), 'active'), :metadata, :now, :now)
            ON CONFLICT(agent_id) DO UPDATE SET
                last_seen = :now,
                client_type = CASE WHEN :client != 'unknown' THEN :client ELSE client_type END,
                hostname = COALESCE(NULLIF(:host, ''), hostname),
                repo = COALESCE(NULLIF(:repo, ''), repo),
                status = COALESCE(NULLIF(:status, ''), status),
                metadata = :metadata
            """,
            {
                "name": name,
                "client": client_type,
                "host": hostname,
                "repo": repo,
                "status": status,
                "metadata": json.dumps(merged, ensure_ascii=False),
                "now": now,
            },
        )
        key = str(merged.get("session_id") or name)
        if before is None:
            conn.execute("UPDATE agents SET session_key = ? WHERE agent_id = ?", (key, name))
        elif before["session_key"] != key:
            topics.identify(conn, name, before["session_key"], key)
        if repo:
            topics.join_folder(conn, key, repo, now)
        return name

    def set_user_wait(self, agent_id: str, question: str) -> None:
        """Report the decision of its user that blocks a known session, or end the report with an empty question."""
        with self._lock, self._connect() as conn:
            key, now = topics.agent_key(conn, agent_id), self.clock()
            with lifetime.answer_of_user(conn, key, now):
                if question:
                    user_waits.report(conn, key, agent_id, question, now)
                else:
                    user_waits.end(conn, key)

    def list_agents(self, online_only: bool = False) -> list[dict[str, Any]]:
        """List the sessions that are not absent, each one under its address, with the title of its conversation."""
        now = self.clock()
        with self._lock, self._connect() as conn:
            names: dict[str, sqlite3.Row] = {}
            for row in conn.execute("SELECT * FROM agents ORDER BY last_seen DESC, registered_at DESC").fetchall():
                names.setdefault(row["session_key"], row)
            signs = presence.read(conn, now)
            rows = [row for row in names.values() if signs.state(row).reachable]
            titles = {r["session_key"]: r["title"] for r in conn.execute("SELECT * FROM session_titles")}
            blocked = user_waits.reporting_sessions(conn) | {key for _, key in lifetime.Reading(conn, now).approvals()}
            agents = [
                {
                    **self._row_to_agent(r, signs),
                    "topics": topics.member_topics(conn, r["session_key"]),
                    "waits_for_user": r["session_key"] in blocked,
                    "title": titles.get(r["session_key"], ""),
                }
                for r in rows
            ]
        if online_only:
            agents = [a for a in agents if a["online"]]
        return agents

    def list_topics(self) -> list[dict[str, Any]]:
        with self._lock, self._connect() as conn:
            return topics.list_topics(conn, self.clock())

    def join_topic(self, agent_id: str, topic: str, create: bool = False) -> list[str]:
        """Follow a topic and return those now followed; raise UnknownTopic unless it exists or `create` is set."""
        with self._lock, self._connect() as conn:
            key = topics.agent_key(conn, agent_id)
            topics.join(conn, key, topic, create, self.clock())
            return topics.member_topics(conn, key)

    def leave_topic(self, agent_id: str, topic: str) -> list[str]:
        with self._lock, self._connect() as conn:
            key = topics.agent_key(conn, agent_id)
            topics.leave(conn, key, topic, self.clock())
            return topics.member_topics(conn, key)

    def set_topic_by_user(self, agent_id: str, topic: str, member: bool | None) -> list[str]:
        """Place (True) or remove (False) a session for the user; None lets the agent decide again."""
        with self._lock, self._connect() as conn:
            key = topics.agent_key(conn, agent_id)
            topics.set_by_user(conn, key, topic, member, self.clock())
            return topics.member_topics(conn, key)

    def take_topic_notices(self, agent_id: str, keep: bool = False) -> dict[str, bool]:
        """Return {topic: placed} for the choices of the user that the session was not told, and forget them unless
        `keep` is set."""
        with self._lock, self._connect() as conn:
            return topics.take_notices(conn, topics.agent_key(conn, agent_id), keep)

    def check_recipient_warning(self, to_agent: str, from_agent: str = "", reply_to: int | None = None) -> str:
        """Return a warning if nobody may read a message to `to_agent` now.

        What does not exist is left to `send_message`, which refuses it.
        """
        now = self.clock()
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
                    topics.require_topic(conn, target, now)
                except topics.UnknownTopic:
                    return ""
                if topics.recipients(conn, target, topics.agent_key(conn, from_agent), now):
                    return ""
            return f"Nobody is active in {target}: no session will receive this message."
        with self.reading() as conn:
            try:
                name = address.find_recipient(conn, target, now, reply_to)
            except ValueError:
                return ""
            row = conn.execute("SELECT * FROM agents WHERE agent_id = ?", (name,)).fetchone()
            if row is None:
                return ""
            state = presence.read(conn, now).state(row)
        if not state.reachable:
            return (
                f"`{name}` has been absent since {lifetime.date(row['last_seen'])}: it receives this message only if its "
                "conversation is opened again within 24 hours."
            )
        if not state.online:
            return f"Recipient `{name}` is not known to be open (last seen on {lifetime.date(row['last_seen'])})."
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
        wake_keys: Collection[str] = (),
    ) -> dict[str, Any]:
        """Store a message for an agent, for a topic (`#name`) or for everyone (`all`).

        `expects_reply` makes it a request: 'one' (one reply is enough) or 'everyone'. `awaiting_user`
        marks a reply that does not answer yet, because its author waits for the user's approval.
        `wake_keys` are the session keys of recipients to wake, that `waking` announced to the user: it is for the
        user, never for agents. A key that is not a recipient is ignored.
        """
        now = self.clock()
        target = _normalize_target(to_agent)
        is_group = target == "all" or target.startswith("#")
        if wake and is_group:
            raise ValueError("wake=true is not allowed for topics and broadcasts ('all'); specify a target agent_id.")
        if expects_reply not in EXPECTS:
            raise ValueError("expects_reply must be 'one' or 'everyone' (or empty).")
        if expects_reply and not is_group:
            expects_reply = "one"
        if awaiting_user and reply_to is None:
            raise ValueError("awaiting_user needs reply_to.")
        wake_flag = 1 if wake else 0
        with self._lock, self._connect() as conn:
            if is_group and target != "all":
                topics.require_topic(conn, target, now)
            elif not is_group and target != USER:
                target = address.find_recipient(conn, target, now, reply_to)
            conversation = lifetime.conversation_of(conn, reply_to)
            if conversation is None and not is_group and USER not in (target, from_agent):
                self._refuse_absent(conn, target, now)
            sender_key = topics.agent_key(conn, from_agent)
            filed_under = topics.message_topic(conn, topic, reply_to, sender_key, target, now)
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
            if not is_group and topics.agent_key(conn, target) in wake_keys:
                conn.execute("UPDATE messages SET wake = 1 WHERE id = ?", (msg_id,))
            lifetime.add(conn, msg_id, conversation, now)
            if is_group:
                topics.snapshot_recipients(conn, msg_id, target, sender_key, now)
                topics.snapshot_absent(conn, msg_id, target, sender_key, now)
            if from_agent == USER:
                conn.executemany(
                    "INSERT OR IGNORE INTO user_seen (message_id, seen_at) VALUES (?, ?)",
                    [(seen, now) for seen in (msg_id, reply_to) if seen is not None],
                )
            if is_group:
                conn.executemany(
                    "UPDATE message_recipients SET wake = 1 WHERE message_id = ? AND session_key = ?",
                    [(msg_id, key) for key in wake_keys],
                )
            row = conn.execute("SELECT * FROM messages WHERE id = ?", (msg_id,)).fetchone()
        return self._row_to_message(row)

    @staticmethod
    def _refuse_absent(conn: sqlite3.Connection, agent_id: str, now: float) -> None:
        """Refuse to start a conversation that nobody would read."""
        row = conn.execute("SELECT * FROM agents WHERE agent_id = ?", (agent_id,)).fetchone()
        if row is not None and not presence.read(conn, now).state(row).reachable:
            raise ValueError(
                f"Nothing was sent: `{agent_id}` is absent, last seen on {lifetime.date(row['last_seen'])}. Write to a "
                "topic or to another session, or ask your user to open its conversation again."
            )

    def settle(self, message_id: int) -> bool:
        """Close a question of the user. Return False if there is no such question."""
        with self._lock, self._connect() as conn:
            return lifetime.settle(conn, message_id, self.clock())

    def close_request(self, message_id: int) -> bool:
        """Stop waiting for replies to a request. Return False if there is no such request."""
        with self._lock, self._connect() as conn:
            return lifetime.close_request(conn, message_id, self.clock())

    def fetch_wake_pending(
        self,
        hostname: str,
        grace_seconds: float = 5.0,
        client_type: str | None = None,
        busy_ttl_seconds: float = ONLINE_SECONDS,
        max_idle_age_seconds: float = 86400.0,
        reminders: bool = False,
    ) -> list[dict[str, Any]]:
        """Return the unread, unclaimed messages that must wake idle (or stale-busy) agents on `hostname`.

        With `reminders`, for a daemon that handles them, each item also lists under `reminders` the questions that
        the user reminded the session of and asked to wake it for, each with the number of its reminder.

        Safeguards:
        - Wakes on direct messages sent with wake=1, and on group messages only for the recipients
          marked when the user sent them (`wake_keys`). A session is woken under its latest name only.
        - Never wakes sessions older than `max_idle_age_seconds` (default 24h).
        - Targets `status='idle'` (after `grace_seconds`) or `status='busy'` (after `busy_ttl_seconds`).
        """
        now = self.clock()
        idle_cutoff = now - max(0.0, grace_seconds)
        with self._lock, self._connect() as conn:
            agent_rows = conn.execute(
                "SELECT * FROM agents WHERE hostname = ? AND (? = '' OR client_type = ?)",
                (hostname, client_type or "", client_type),
            ).fetchall()
            names = topics.current_names(conn, now)
            reading = lifetime.Reading(conn, now)
            signs = presence.read(conn, now)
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
                msg_rows = reading.wakes(aid, key, idle_cutoff, reminders)
                reminded = reading.reminders(aid, key) if reminders else []
                if msg_rows or reminded:
                    item = {
                        "agent": self._row_to_agent(arow, signs),
                        "messages": [self._delivered(conn, m) for m in msg_rows],
                    }
                    if reminders:
                        item["reminders"] = [
                            {**self._row_to_message(m), "earlier": lifetime.earlier(conn, m), "reminder": m["reminder"]}
                            for m in reminded
                        ]
                    results.append(item)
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
        now = self.clock()
        expires = now + max(1.0, ttl_seconds)
        claimed: list[int] = []
        with self._lock, self._connect() as conn:
            key = topics.agent_key(conn, agent_id)
            for mid in message_ids:
                if lifetime.settled(conn, int(mid)):
                    continue  # the user settled it after the daemon selected it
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
        now = self.clock()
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
        now = self.clock()
        with self._lock, self._connect() as conn:
            self._write_reads(conn, agent_id, [int(mid) for mid in message_ids], now)
        return len(message_ids)

    def mark_reserved_read(self, agent_id: str, message_ids: list[int]) -> int:
        """Mark as read the messages that a wake-up reserved for this session, under any of its names."""
        now = self.clock()
        with self._lock, self._connect() as conn:
            key = topics.agent_key(conn, agent_id)
            count = 0
            for mid in message_ids:
                count += conn.execute(
                    """
                    UPDATE message_reads SET state = 'read', read_at = ?, expires_at = NULL
                    WHERE message_id = ? AND session_key = ? AND state = 'claimed'
                    """,
                    (now, mid, key),
                ).rowcount
                reminded = conn.execute(
                    "DELETE FROM message_reminders WHERE message_id = ? AND session_key = ? AND expires_at IS NOT NULL",
                    (mid, key),
                ).rowcount
                if reminded:
                    self._write_reads(conn, agent_id, [int(mid)], now)
                count += reminded
            return count

    def claim_reminders(
        self, agent_id: str, reminder_ids: list[int], ttl_seconds: float = 180.0
    ) -> tuple[float, list[int]]:
        """Reserve reminders for one wake daemon, as `claim_messages` does; returns the claim time and those reserved.

        A reminder that no longer waits for this session (`lifetime._REMINDED`) is left out.
        """
        now = self.clock()
        expires = now + max(1.0, ttl_seconds)
        claimed: list[int] = []
        with self._lock, self._connect() as conn:
            key = topics.agent_key(conn, agent_id)
            reading = lifetime.Reading(conn, now)
            waiting = {int(row["reminder"]) for row in reading.reminders(agent_id, key)}
            for rid in (int(i) for i in reminder_ids if int(i) in waiting):
                cur = conn.execute(
                    """
                    UPDATE message_reminders SET expires_at = ?
                    WHERE id = ? AND session_key = ? AND (expires_at IS NULL OR expires_at <= ?)
                    """,
                    (expires, rid, key, now),
                )
                if cur.rowcount > 0:
                    claimed.append(rid)
        return now, claimed

    def release_reminders(self, agent_id: str, reminder_ids: list[int]) -> int:
        """Give back reminders that a wake-up could not deliver."""
        with self._lock, self._connect() as conn:
            key = topics.agent_key(conn, agent_id)
            return sum(
                conn.execute(
                    "UPDATE message_reminders SET expires_at = NULL WHERE id = ? AND session_key = ? AND expires_at IS NOT NULL",
                    (int(rid), key),
                ).rowcount
                for rid in reminder_ids
            )

    def remind(self, message_id: int, keys: set[str], wake_keys: set[str]) -> int:
        """Remind sessions of a question of the user; raise lifetime.NotRemindable when it cannot be."""
        with self._lock, self._connect() as conn:
            return lifetime.remind(conn, message_id, keys, wake_keys, self.clock())

    @staticmethod
    def _write_reads(conn: sqlite3.Connection, agent_id: str, message_ids: list[int], now: float) -> None:
        """Record that a session read messages, and remove its reminders of them. A read receipt keeps its time."""
        key = topics.agent_key(conn, agent_id)
        conn.executemany(
            """
            INSERT INTO message_reads (message_id, agent_id, read_at, state, expires_at, session_key)
            VALUES (?, ?, ?, 'read', NULL, ?)
            ON CONFLICT(message_id, agent_id) DO UPDATE SET
                read_at = CASE WHEN message_reads.state = 'read' THEN message_reads.read_at ELSE excluded.read_at END,
                session_key = excluded.session_key,
                state = 'read',
                expires_at = NULL
            """,
            [(mid, agent_id, now, key) for mid in message_ids],
        )
        conn.executemany(
            "DELETE FROM message_reminders WHERE message_id = ? AND session_key = ?",
            [(mid, key) for mid in message_ids],
        )

    def record_wake_note(
        self,
        agent_id: str,
        handled_messages: list[dict[str, Any]],
        since_ts: float,
    ) -> dict[str, Any]:
        """Record a summary of a background wake turn so the interactive session is notified next turn."""
        now = self.clock()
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
        now = self.clock()
        with self._lock, self._connect() as conn:
            rows = lifetime.Reading(conn, now).inbox(agent_id, topics.agent_key(conn, agent_id), limit)
            if mark_read and rows:
                self._write_reads(conn, agent_id, [r["id"] for r in rows], now)
            return [self._delivered(conn, r) for r in rows]

    def _delivered(self, conn: sqlite3.Connection, row: sqlite3.Row) -> dict[str, Any]:
        """Return a message for its recipient, who may have to read the ones before, and whether it is a reminder."""
        delivered = {**self._row_to_message(row), "earlier": lifetime.earlier(conn, row)}
        if "reminder" in row.keys() and row["reminder"]:  # noqa: SIM118 (`in` on a Row looks at its values)
            delivered["reminder"] = True
        return delivered

    def take_missed(self, agent_id: str, keep: bool = False) -> dict[str, int]:
        """Return how many messages this session will never receive, only once: by topic, or "" if sent to it or to all.

        They were sent while it was away, or their conversation was archived before it read them.
        """
        now = self.clock()
        with self._lock, self._connect() as conn:
            key = topics.agent_key(conn, agent_id)
            rows = lifetime.Reading(conn, now).missed(agent_id, key)
            if not keep:
                conn.executemany(
                    """
                    INSERT INTO message_reads (message_id, agent_id, read_at, state, session_key)
                    VALUES (?, ?, ?, 'missed', ?)
                    ON CONFLICT(message_id, agent_id) DO UPDATE SET state = 'missed', session_key = excluded.session_key
                    """,
                    [(row["id"], agent_id, now, key) for row in rows],
                )
            missed = Counter(topics.take_missed(conn, key, keep))
            missed.update(row["to_agent"][1:] if row["to_agent"].startswith("#") else "" for row in rows)
            return dict(sorted(missed.items()))

    def take_unread(self, agent_id: str, keep: bool = False) -> list[dict[str, Any]]:
        """Return the messages of this session that were archived without a reader or the expected replies, only once."""
        now = self.clock()
        with self._lock, self._connect() as conn:
            reading = lifetime.Reading(conn, now)
            rows = reading.archived_untold(agent_id, topics.agent_key(conn, agent_id))
            if not keep:
                conn.executemany("UPDATE messages SET told = 1 WHERE id = ?", [(row["id"],) for row in rows])
            found = [
                self._row_to_message(row) | {"status": reading.status(row)}
                for row in rows
                if (reading.waits(row) if row["expects_reply"] else not reading.status(row)["read"])
            ]
        return found

    def erase(self, days: float) -> None:
        """Erase the conversations and the sessions without any activity for `days`; 0 keeps everything."""
        with self._lock, self._connect() as conn:
            lifetime.erase(conn, days, self.clock())

    def conversation(self, agent_id: str, message_id: int) -> dict[str, Any]:
        """Return the messages of the conversation of a message, archived or not."""
        with self.reading() as conn:
            number = lifetime.conversation_of(conn, message_id)
            if number is None:
                raise ValueError(f"There is no message #{message_id}.")
            key = topics.agent_key(conn, agent_id)
            rows = conn.execute("SELECT * FROM messages WHERE conversation = ? ORDER BY id", (number,)).fetchall()
            if not any(not row["to_key"] or key in (row["from_key"], row["to_key"]) for row in rows):
                raise ValueError(f"You are not part of the conversation of message #{message_id}.")
            reading = lifetime.Reading(conn, self.clock())
            return {
                "conversation": number,
                "archived": not reading.active(number),
                "messages": [self._in_history(reading, row, agent_id, key) for row in rows],
            }

    def _in_history(self, reading: lifetime.Reading, row: sqlite3.Row, agent_id: str, key: str) -> dict[str, Any]:
        conn = reading.conn
        read = conn.execute(
            "SELECT 1 FROM message_reads WHERE message_id = ? AND state != 'missed' AND (agent_id = ? OR session_key = ?)",
            (row["id"], agent_id, key),
        ).fetchone()
        return {
            **self._row_to_message(row),
            "read": read is not None,
            "status": reading.status(row),
            "archived": not reading.active(int(row["conversation"])),
        }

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
                where.append(f"({topics.FOR_SESSION} OR {sent} OR m.to_agent = 'all' OR {group})")
                row = conn.execute("SELECT registered_at FROM agents WHERE agent_id = ?", (agent_id,)).fetchone()
                params["registered_at"] = row["registered_at"] if row else 0.0
            rows = conn.execute(
                f"""
                SELECT m.* FROM messages m
                {"WHERE " + " AND ".join(where) if where else ""}
                ORDER BY m.id DESC
                LIMIT :limit
                """,
                params,
            ).fetchall()
            reading = lifetime.Reading(conn, self.clock())
            return [self._in_history(reading, r, params["agent"], params["key"]) for r in reversed(rows)]

    @staticmethod
    def _row_to_agent(row: sqlite3.Row, signs: presence.Signs) -> dict[str, Any]:
        state = signs.state(row)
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
            "conversation": row["conversation"],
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
