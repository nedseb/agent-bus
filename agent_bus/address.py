"""The address of a session: computed from its conversation, it never changes and cannot be chosen.

The functions that take a connection find the session that an address, or a name from before addresses, belongs to.
"""

from __future__ import annotations

import re
import sqlite3

from . import presence
from .clients import client_facts
from .session_state import REACHABLE_SECONDS

CODE_LENGTH = 8
_LONGER_BY = 4  # when two sessions share the same characters


class UnknownAddress(ValueError):
    def __init__(self, name: str) -> None:
        super().__init__(f"No session has the address `{name}`. Use bus_list_agents to list the sessions.")


class SharedAddress(ValueError):
    """Several sessions share these characters."""


def build_address(client_type: str, hostname: str, session_id: str, length: int = CODE_LENGTH) -> str:
    """Return the address of a conversation (e.g. claude@host:1a2b3c4d), or "" when its identifier has no letters."""
    letters = "".join(ch for ch in session_id if ch.isalnum())
    code = letters[-length:] if client_facts(client_type).starts_with_time else letters[:length]
    return f"{client_type}@{hostname}:{code}" if code else ""


def own_address(conn: sqlite3.Connection, name: str, client_type: str, hostname: str, session_id: str) -> str:
    """Return the address of a session that contacts the bus as `name`.

    Tool servers of the previous versions do not always give `session_id`, and can give a name that was chosen.
    """
    if not session_id:
        row = conn.execute("SELECT * FROM agents WHERE agent_id = ?", (name,)).fetchone()
        if row is None or row["session_key"] == name:
            return name
        client_type, hostname, session_id = row["client_type"], row["hostname"], row["session_key"]
    if client_type in ("", "unknown") or not hostname:
        known = conn.execute(
            "SELECT * FROM agents WHERE session_key = ? ORDER BY last_seen DESC, registered_at DESC", (session_id,)
        ).fetchone()
        if known:
            client_type, hostname = known["client_type"], known["hostname"]
    if session_id == name or client_type in ("", "unknown") or not hostname:
        return name
    letters = sum(ch.isalnum() for ch in session_id)
    for length in range(CODE_LENGTH, max(letters, CODE_LENGTH) + _LONGER_BY, _LONGER_BY):
        address = build_address(client_type, hostname, session_id, length)
        if not address:
            break
        owner = conn.execute("SELECT session_key FROM agents WHERE agent_id = ?", (address,)).fetchone()
        if owner is None or owner["session_key"] in (session_id, address):
            return address
    return name


def find_recipient(conn: sqlite3.Connection, name: str, now: float, reply_to: int | None = None) -> str:
    """Return the name under which the bus knows the session that `name` designates.

    Raise UnknownAddress, or SharedAddress when several active sessions match. A reply goes to the session that wrote
    the message, even then.
    """
    found: dict[str, sqlite3.Row] = {}
    for row in conn.execute("SELECT * FROM agents ORDER BY last_seen, registered_at").fetchall():
        if _is_called(row, name, now):
            found[row["session_key"]] = row
    if reply_to is not None:
        parent = conn.execute("SELECT from_agent, from_key FROM messages WHERE id = ?", (reply_to,)).fetchone()
        if parent and (parent["from_agent"] == name or parent["from_key"] in found):
            author = conn.execute(
                "SELECT agent_id FROM agents WHERE session_key = ? ORDER BY last_seen DESC, registered_at DESC",
                (parent["from_key"],),
            ).fetchone()
            if author:
                return own_address(conn, author["agent_id"], "", "", "")
    signs = presence.read(conn, now)
    active = {key: row for key, row in found.items() if signs.state(row).reachable}
    if active:
        found = active
    if not found:
        raise UnknownAddress(name)
    if len(found) > 1:
        raise SharedAddress(_choices(conn, name, list(found.values())))
    return own_address(conn, next(iter(found.values()))["agent_id"], "", "", "")


def _is_called(row: sqlite3.Row, name: str, now: float) -> bool:
    client_type, hostname, key = row["client_type"], row["hostname"], row["session_key"]
    place = f"{client_type}@{hostname}"
    if key != row["agent_id"]:
        code = re.fullmatch(r".*:([0-9A-Za-z]+)", name)
        if code and len(code[1]) >= CODE_LENGTH and build_address(client_type, hostname, key, len(code[1])) == name:
            return True
    if row["agent_id"] != name:
        return False
    if key == name and name != place:
        return True  # no identifier is known: this name is all that the bus has
    # A name chosen before addresses, or the plain one of a client, which tells no session from another
    address = build_address(client_type, hostname, key)
    return address == name or float(row["last_seen"]) >= now - REACHABLE_SECONDS


def _choices(conn: sqlite3.Connection, name: str, rows: list[sqlite3.Row]) -> str:
    def longer(row: sqlite3.Row, length: int) -> str:
        return build_address(row["client_type"], row["hostname"], row["session_key"], length)

    length = CODE_LENGTH + _LONGER_BY
    longest = max(len(row["session_key"]) for row in rows)
    while len({longer(row, length) for row in rows}) < len(rows) and length < longest:
        length += _LONGER_BY
    lines = [f"Several sessions match `{name}`: nothing was sent. Use one of these addresses:"]
    for row in rows:
        title = conn.execute("SELECT title FROM session_titles WHERE session_key = ?", (row["session_key"],)).fetchone()
        details = [f'"{title["title"]}"' if title else "", f"[{row['repo']}]" if row["repo"] else ""]
        lines.append(" ".join(["-", f"`{longer(row, length)}`", *filter(None, details)]))
    return "\n".join(lines)


def give_addresses(conn: sqlite3.Connection) -> None:
    """Give its address to each session known under another name, when the bus is updated.

    The other name stays: agents can use it for a day.
    """
    names: dict[str, sqlite3.Row] = {}
    since: dict[str, float] = {}
    for row in conn.execute("SELECT * FROM agents ORDER BY last_seen, registered_at").fetchall():
        key = row["session_key"]
        names[key] = row
        since[key] = min(row["registered_at"], since.get(key, row["registered_at"]))
    for key, row in names.items():
        name, address = row["agent_id"], own_address(conn, row["agent_id"], "", "", "")
        if address == name:
            continue
        # The session keeps its age: messages to all sent before its first contact are not for it. Its latest name is
        # the one in use, so the address must come just after the other one.
        values = {**dict(row), "agent_id": address, "registered_at": since[key], "last_seen": row["last_seen"] + 0.001}
        marks = ", ".join("?" * len(values))
        # It can have had its address as a name before it chose the other one
        conn.execute(f"INSERT OR REPLACE INTO agents ({', '.join(values)}) VALUES ({marks})", list(values.values()))
        conn.execute("UPDATE wake_notes SET agent_id = ? WHERE agent_id = ? AND delivered = 0", (address, name))
