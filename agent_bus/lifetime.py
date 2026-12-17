"""The lifecycle of a message: who read it and who answered, and how long its conversation lives.

A request is unread, waiting, waiting for the user, answered, closed, or received by nobody. A conversation is active
until a day after its last message, and while it waits for the user. Only then are its messages delivered; then it is
archived, then erased. Nothing changes these states but the messages and their replies: they are computed at each
reading. Every function takes an open connection; a `Reading` computes each state once for one operation.
"""

from __future__ import annotations

import json
import sqlite3
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from typing import Any

from . import presence, topics, user_waits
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


# What the page is told of a message, so that it does not compute the lifecycle again


def settleable(message: Mapping[str, Any], status: dict[str, Any], archived: bool) -> bool:
    """Whether the user can mark a message as settled: an open question of theirs that a session received, in an
    active conversation."""
    question = message["from_agent"] == USER and bool(message["expects_reply"])
    return question and status["state"] not in ("closed", "nobody") and not archived


def reading_key(message: Mapping[str, Any], status: dict[str, Any], recipient: dict[str, Any]) -> str:
    """Return the key of the text of the page that says what a recipient did with a message."""
    if recipient["agent_id"] == USER:
        return "youAnswered" if recipient["reply"] else "youRead" if recipient["read"] else "youUnread"
    if recipient["reply"]:
        return "personAnswered" if recipient["reply"] == "answered" else "personNeedsUser"
    if not recipient["read"]:
        settled = message["from_agent"] == USER and status["state"] == "closed"
        return "personSettledUnread" if settled else "personUnread"
    return "personRead" if message["expects_reply"] else "personReadOnly"


ARCHIVED_AFTER = 86400.0
DAY = 86400.0

# Already read, or reserved by a wake-up in progress, by the session `:key`.
# A direct message has a single reader. A message to a group is tracked per session only, because a name may
# have belonged to another session that received it too. A question that the user closed is no longer for anyone.
_TAKEN = f"""(EXISTS (
    SELECT 1 FROM message_reads o
    WHERE o.message_id = m.id
      AND (o.session_key = :key OR m.to_key != '')
      AND (o.state = 'read' OR o.expires_at > :now)
) OR (m.from_key = '{USER}' AND m.closed_at IS NOT NULL))"""

# The user reminds the session `:key` of the question `m`, and the reminder waits: no wake-up has claimed it or the
# question itself, the session has not replied, and the question is not settled. `_DELIVERED` is checked beside it.
_REMINDED = """(EXISTS (
    SELECT 1 FROM message_reminders r
    WHERE r.message_id = m.id AND r.session_key = :key AND (r.expires_at IS NULL OR r.expires_at <= :now)
) AND m.closed_at IS NULL
  AND NOT EXISTS (SELECT 1 FROM messages a WHERE a.reply_to = m.id AND a.from_key = :key)
  AND NOT EXISTS (
      SELECT 1 FROM message_reads o
      WHERE o.message_id = m.id AND o.session_key = :key AND o.state = 'claimed' AND o.expires_at > :now
  ))"""

# A wake-up in progress has claimed the reminder of `m` for the session `:key`
_REMINDER_TAKEN = """EXISTS (
    SELECT 1 FROM message_reminders r WHERE r.message_id = m.id AND r.session_key = :key AND r.expires_at > :now
)"""

_WAKE_REMINDER = """EXISTS (
    SELECT 1 FROM message_reminders r WHERE r.message_id = m.id AND r.session_key = :key AND r.wake = 1
)"""

# The message `m` belongs to an active conversation, and was not sent before the reply that opened it again.
# `:active` is `Reading.active_set`.
_DELIVERED = """(m.conversation IN (SELECT value FROM json_each(:active))
    AND m.id >= (SELECT reopened_by FROM conversations c WHERE c.id = m.conversation))"""


class Erased(ValueError):
    def __init__(self, message_id: int) -> None:
        super().__init__(
            f"The conversation of message #{message_id} was erased, because nobody wrote in it for a long time. "
            "Start a new one, without reply_to."
        )


class Reading:
    """What one operation reads of the lifecycle. Each state is computed once, when it is first asked for."""

    def __init__(self, conn: sqlite3.Connection, now: float) -> None:
        self.conn = conn
        self.now = now
        self._states: dict[int, dict[str, Any]] = {}
        self._active: set[int] | None = None
        self._reopened: dict[int, int | None] = {}

    def status(self, message: sqlite3.Row) -> dict[str, Any]:
        """Return the state of a message and of each of its recipients, as `message_status` does."""
        number = int(message["id"])
        if number not in self._states:
            self._states[number] = message_status(self.conn, message)
        return self._states[number]

    def waits(self, message: sqlite3.Row) -> bool:
        """Whether a request still waits for a reply."""
        return is_waiting(self.status(message))

    def active_set(self) -> set[int]:
        """Return the conversations that are not archived."""
        if self._active is None:
            recent = self.conn.execute(
                "SELECT id FROM conversations WHERE MAX(last_at, answered_at) >= ?", (self.now - ARCHIVED_AFTER,)
            ).fetchall()
            self._active = {int(row["id"]) for row in recent} | {number for number, _ in _waiting(self)}
        return self._active

    def active(self, conversation: int) -> bool:
        return conversation in self.active_set()

    def delivered(self, message: sqlite3.Row) -> bool:
        """Whether the bus still delivers a message: `_DELIVERED`, said in Python."""
        number = int(message["conversation"])
        if not self.active(number):
            return False
        if number not in self._reopened:
            row = self.conn.execute("SELECT reopened_by FROM conversations WHERE id = ?", (number,)).fetchone()
            self._reopened[number] = row["reopened_by"] if row else None
        reopened_by = self._reopened[number]
        return reopened_by is not None and int(message["id"]) >= reopened_by

    def _params(self, agent_id: str, key: str) -> dict[str, Any]:
        return {"agent": agent_id, "key": key, "now": self.now, "active": json.dumps(sorted(self.active_set()))}

    def inbox(self, agent_id: str, key: str, limit: int) -> list[sqlite3.Row]:
        """Return the messages that the bus still delivers to a session, and that it has not taken, oldest first.

        A message that the user reminded it of comes once, with `reminder` set, even if the session had not read it.
        """
        return self.conn.execute(
            f"""
            SELECT m.*, {_REMINDED} AS reminder FROM messages m
            WHERE (NOT {_TAKEN} OR {_REMINDED}) AND NOT {_REMINDER_TAKEN} AND {topics.ADDRESSED} AND {_DELIVERED}
            ORDER BY m.id ASC
            LIMIT :limit
            """,
            self._params(agent_id, key) | {"limit": limit},
        ).fetchall()

    def missed(self, agent_id: str, key: str) -> list[sqlite3.Row]:
        """Return the messages for a session that the bus no longer delivers, and that it was not told of yet."""
        return self.conn.execute(
            f"""
            SELECT m.id, m.to_agent FROM messages m
            WHERE NOT {_TAKEN} AND {topics.ADDRESSED} AND NOT {_DELIVERED}
              AND NOT EXISTS (
                  SELECT 1 FROM message_reads r
                  WHERE r.message_id = m.id AND r.session_key = :key AND r.state = 'missed'
              )
            """,
            self._params(agent_id, key),
        ).fetchall()

    def wakes(self, agent_id: str, key: str, sent_before: float, reminders: bool = False) -> list[sqlite3.Row]:
        """Return the messages sent before `sent_before` that must wake a session: direct ones sent with `wake`, and
        those to its groups for which the user woke it.

        With `reminders`, for a wake daemon that handles them, a message that a reminder will wake for is left out.
        """
        replaced = f"AND NOT ({_REMINDED} AND {_WAKE_REMINDER})" if reminders else ""
        return self.conn.execute(
            f"""
            SELECT m.* FROM messages m
            WHERE NOT {_TAKEN}
              AND NOT {_REMINDER_TAKEN} {replaced}
              AND {_DELIVERED}
              AND m.created_at <= :sent_before
              AND (
                  (m.wake = 1 AND {topics.FOR_SESSION})
                  OR m.id IN (SELECT message_id FROM message_recipients WHERE session_key = :key AND wake = 1)
              )
            ORDER BY m.id ASC
            LIMIT 20
            """,
            self._params(agent_id, key) | {"sent_before": sent_before},
        ).fetchall()

    def reminders(self, agent_id: str, key: str) -> list[sqlite3.Row]:
        """Return the reminders for which the user asked to wake a session, with their question and their number."""
        return self.conn.execute(
            f"""
            SELECT m.*, (SELECT r.id FROM message_reminders r WHERE r.message_id = m.id AND r.session_key = :key)
                AS reminder
            FROM messages m
            WHERE {_REMINDED} AND {_WAKE_REMINDER} AND {topics.ADDRESSED} AND {_DELIVERED}
            ORDER BY m.id ASC
            LIMIT 20
            """,
            self._params(agent_id, key),
        ).fetchall()

    def archived_untold(self, agent_id: str, key: str) -> list[sqlite3.Row]:
        """Return the direct messages and the requests of a session that were archived, and that it was not told of."""
        return self.conn.execute(
            f"""
            SELECT * FROM messages m
            WHERE m.from_key = :key AND m.told = 0 AND m.to_agent != '{USER}'
              AND (m.to_key != '' OR m.expects_reply != '') AND NOT {_DELIVERED}
            ORDER BY m.id
            """,
            self._params(agent_id, key),
        ).fetchall()

    def approvals(self) -> set[tuple[int, str]]:
        """Return the conversations where a reply waits for an approval of the user, each with the session that waits."""
        return _approvals(self)


def _approvals(reading: Reading) -> set[tuple[int, str]]:
    rows = reading.conn.execute(
        """
        SELECT q.*, r.id AS reply, r.from_key AS waiting FROM messages r JOIN messages q ON q.id = r.reply_to
        WHERE r.awaiting_user = ? AND q.expects_reply != '' AND q.closed_at IS NULL
        """,
        (user_waits.WAITS,),
    ).fetchall()
    found = set()
    for row in rows:
        status = reading.status(row)
        # A later reply of the same session may have replaced this one
        if is_waiting(status) and any(r["reply_id"] == row["reply"] for r in status["recipients"]):
            found.add((int(row["conversation"]), str(row["waiting"])))
    return found


def _waiting(reading: Reading) -> set[tuple[int, str]]:
    """Return the conversations that wait for the user, each with the session that waits."""
    conn = reading.conn
    questions = conn.execute(
        "SELECT * FROM messages WHERE to_agent = ? AND expects_reply != '' AND closed_at IS NULL", (USER,)
    ).fetchall()
    # What was already archived when the session began to wait has nothing to do with it
    blocked = conn.execute(
        """
        SELECT DISTINCT c.id, w.session_key
        FROM user_waits w
        JOIN messages m ON m.from_key = w.session_key OR m.to_key = w.session_key OR (
            m.expects_reply != ''  -- an announcement to a group asks nothing
            AND m.id IN (SELECT message_id FROM message_recipients WHERE session_key = w.session_key)
        )
        JOIN conversations c ON c.id = m.conversation
        WHERE MAX(c.last_at, c.answered_at) >= w.created_at - ?
        """,
        (ARCHIVED_AFTER,),
    ).fetchall()
    return (
        _approvals(reading)
        | {(int(q["conversation"]), str(q["from_key"])) for q in questions if reading.waits(q)}
        | {(int(row["id"]), str(row["session_key"])) for row in blocked}
    )


def active(conn: sqlite3.Connection, now: float) -> set[int]:
    """Return the conversations that are not archived."""
    return Reading(conn, now).active_set()


@contextmanager
def answer_of_user(conn: sqlite3.Connection, session_key: str, now: float) -> Iterator[None]:
    """Give a day to the conversations that a session stops blocking in this block: it can now go on.

    Without it, the answer to a question of Friday would archive on Monday what the session needs to continue.
    """
    before = {number for number, key in _waiting(Reading(conn, now)) if key == session_key}
    yield
    if before:
        ended = before - {number for number, key in _waiting(Reading(conn, now)) if key == session_key}
        conn.executemany("UPDATE conversations SET answered_at = ? WHERE id = ?", [(now, number) for number in ended])


def settle(conn: sqlite3.Connection, message_id: int, now: float) -> bool:
    """Close a question of the user. Return False if there is no such question."""
    cur = conn.execute(
        "UPDATE messages SET closed_at = COALESCE(closed_at, ?) WHERE id = ? AND from_key = ? AND expects_reply != ''",
        (now, message_id, USER),
    )
    conn.execute("DELETE FROM message_reminders WHERE message_id = ?", (message_id,))
    return cur.rowcount > 0


def settled(conn: sqlite3.Connection, message_id: int) -> bool:
    """Whether the user settled this question of theirs: it is no longer for anyone, as `_TAKEN` says."""
    row = conn.execute(
        "SELECT 1 FROM messages WHERE id = ? AND from_key = ? AND closed_at IS NOT NULL", (message_id, USER)
    ).fetchone()
    return row is not None


class NotRemindable(ValueError):
    """A question that cannot be reminded: `code` says why, for the page."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def remindable(conn: sqlite3.Connection, message_id: int, now: float) -> sqlite3.Row:
    """Return a question of the user that can be reminded, or raise NotRemindable."""
    message = conn.execute(
        "SELECT * FROM messages WHERE id = ? AND from_key = ? AND expects_reply != ''", (message_id, USER)
    ).fetchone()
    if message is None:
        raise NotRemindable("not_found")
    if message["closed_at"] is not None:
        raise NotRemindable("settled")
    if not _recipients_of(conn, message):
        raise NotRemindable("nobody")
    if not Reading(conn, now).delivered(message):
        raise NotRemindable("not_delivered")
    return message


def _recipients_of(conn: sqlite3.Connection, message: sqlite3.Row) -> list[str]:
    if message["to_key"]:
        return [str(message["to_key"])]
    rows = conn.execute("SELECT session_key FROM message_recipients WHERE message_id = ?", (message["id"],)).fetchall()
    return [str(row["session_key"]) for row in rows]


def concerned(conn: sqlite3.Connection, message: sqlite3.Row, now: float) -> list[str]:
    """Return the session keys that a reminder of a question concerns: the recipients stored when it was sent that
    have not read it and, when everyone must answer, those that read it without replying. A session that a wake-up
    in progress delivers the question or its reminder to is left out."""
    found = []
    for key in _recipients_of(conn, message):
        replied = conn.execute(
            "SELECT 1 FROM messages WHERE reply_to = ? AND from_key = ?", (message["id"], key)
        ).fetchone()
        held = conn.execute(
            """
            SELECT 1 FROM message_reads WHERE message_id = ? AND session_key = ? AND state = 'claimed' AND expires_at > ?
            UNION ALL
            SELECT 1 FROM message_reminders WHERE message_id = ? AND session_key = ? AND expires_at > ?
            """,
            (message["id"], key, now, message["id"], key, now),
        ).fetchone()
        if replied or held:
            continue
        read = conn.execute(
            """
            SELECT 1 FROM message_reads
            WHERE message_id = ? AND state = 'read' AND (session_key = ? OR ? != '')
            """,
            (message["id"], key, message["to_key"]),
        ).fetchone()
        if not read or message["expects_reply"] == "everyone":
            found.append(key)
    return found


def remind(conn: sqlite3.Connection, message_id: int, keys: set[str], wake_keys: set[str], now: float) -> int:
    """Remind the sessions `keys` of a question of the user, if it concerns them; wake those of `wake_keys`.

    A new reminder replaces the one that waits, not one that a wake-up has claimed. Return how many were reminded.
    """
    message = remindable(conn, message_id, now)
    count = 0
    for key in (key for key in concerned(conn, message, now) if key in keys):
        count += conn.execute(
            """
            INSERT INTO message_reminders (message_id, session_key, wake, created_at) VALUES (?, ?, ?, ?)
            ON CONFLICT(message_id, session_key) DO UPDATE SET wake = excluded.wake, created_at = excluded.created_at
            WHERE message_reminders.expires_at IS NULL OR message_reminders.expires_at <= excluded.created_at
            """,
            (message_id, key, int(key in wake_keys), now),
        ).rowcount
    return count


def close_request(conn: sqlite3.Connection, message_id: int, now: float) -> bool:
    """Stop waiting for replies to a request. Return False if there is no such request."""
    cur = conn.execute("UPDATE messages SET closed_at = ? WHERE id = ? AND expects_reply != ''", (now, message_id))
    return cur.rowcount > 0


def close_conversation(conn: sqlite3.Connection, message_id: int, now: float) -> None:
    """Stop waiting for the replies that are missing in the conversation of a message."""
    reading = Reading(conn, now)
    rows = conn.execute(
        """
        SELECT * FROM messages
        WHERE conversation = (SELECT conversation FROM messages WHERE id = ?) AND expects_reply != ''
        """,
        (message_id,),
    ).fetchall()
    waiting = [row["id"] for row in rows if reading.waits(row)]
    conn.executemany("UPDATE messages SET closed_at = ? WHERE id = ?", [(now, number) for number in waiting])


def conversation_of(conn: sqlite3.Connection, message_id: int | None) -> int | None:
    """Return the conversation of a message, or None if this number was never given; raise Erased if it was."""
    if message_id is None:
        return None
    row = conn.execute("SELECT conversation FROM messages WHERE id = ?", (message_id,)).fetchone()
    if row:
        return int(row["conversation"])
    last = conn.execute("SELECT seq FROM sqlite_sequence WHERE name = 'messages'").fetchone()
    if last and 0 < message_id <= last["seq"]:
        raise Erased(message_id)
    return None


def add(conn: sqlite3.Connection, message_id: int, conversation: int | None, now: float) -> None:
    """File a new message in its conversation, or in a new one. A reply opens an archived conversation again."""
    if conversation is None:
        conversation = message_id
        conn.execute("INSERT INTO conversations (id, last_at) VALUES (?, ?)", (conversation, now))
    elif conversation not in active(conn, now):
        conn.execute("UPDATE conversations SET reopened_by = ? WHERE id = ?", (message_id, conversation))
    conn.execute("UPDATE conversations SET last_at = ? WHERE id = ?", (now, conversation))
    conn.execute("UPDATE messages SET conversation = ? WHERE id = ?", (conversation, message_id))


def earlier(conn: sqlite3.Connection, message: sqlite3.Row) -> int:
    """Return how many messages come before the one that opened its conversation again; 0 for any other message."""
    row = conn.execute(
        """
        SELECT COUNT(*) AS number FROM messages m JOIN conversations c ON c.id = m.conversation
        WHERE c.id = ? AND c.reopened_by = ? AND m.id < c.reopened_by
        """,
        (message["conversation"], message["id"]),
    ).fetchone()
    return int(row["number"])


def file_existing(conn: sqlite3.Connection, now: float) -> None:
    """Give a conversation to the messages that have none: those of the versions before conversations had an end."""
    rows = conn.execute("SELECT id, reply_to, created_at FROM messages WHERE conversation = 0 ORDER BY id").fetchall()
    for row in rows:
        parent = conn.execute("SELECT conversation FROM messages WHERE id = ?", (row["reply_to"],)).fetchone()
        number = parent["conversation"] if parent and parent["conversation"] else row["id"]
        conn.execute("UPDATE messages SET conversation = ? WHERE id = ?", (number, row["id"]))
        conn.execute(
            """
            INSERT INTO conversations (id, last_at) VALUES (?, ?)
            ON CONFLICT(id) DO UPDATE SET last_at = MAX(last_at, excluded.last_at)
            """,
            (number, row["created_at"]),
        )
    if rows:  # their senders are not told now of what happened long ago
        conn.execute(
            "UPDATE messages SET told = 1 WHERE conversation NOT IN (SELECT value FROM json_each(?))",
            (json.dumps(sorted(active(conn, now))),),
        )


def erase(conn: sqlite3.Connection, days: float, now: float) -> None:
    """Erase the conversations and the sessions without any activity for `days`, or nothing if it is 0."""
    presence.forget(conn, now)
    if days <= 0:
        return
    before = now - days * DAY
    ended = "SELECT id FROM conversations WHERE MAX(last_at, answered_at) < ?"
    old = f"SELECT id FROM messages WHERE conversation IN ({ended})"
    for table in ("user_seen", "message_reads", "message_recipients", "message_reminders"):
        conn.execute(f"DELETE FROM {table} WHERE message_id IN ({old})", (before,))
    conn.execute(f"DELETE FROM messages WHERE id IN ({old})", (before,))
    conn.execute(f"DELETE FROM conversations WHERE id IN ({ended})", (before,))
    conn.execute("DELETE FROM wake_notes WHERE created_at < ?", (before,))  # they quote messages
    conn.execute("DELETE FROM user_waits WHERE created_at < ?", (before,))

    # The conversations that remain still name their sessions, and a reply can be for them
    gone = """SELECT session_key FROM agents GROUP BY session_key HAVING MAX(last_seen) < ?
        AND session_key NOT IN (SELECT from_key FROM messages UNION SELECT to_key FROM messages)
        AND session_key NOT IN (SELECT value FROM json_each(?))"""
    names = f"SELECT agent_id FROM agents WHERE session_key IN ({gone})"
    values = (before, json.dumps(sorted(presence.read(conn, now).open_sessions)))
    conn.execute(f"DELETE FROM wake_notes WHERE agent_id IN ({names})", values)
    for table in (
        "session_titles",
        "topic_members",
        "user_waits",
        "missed_notices",
        "topic_notices",
        "message_reminders",
        "agents",
    ):
        conn.execute(f"DELETE FROM {table} WHERE session_key IN ({gone})", values)


def date(at: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(at))
