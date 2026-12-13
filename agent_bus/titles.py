"""Titles that the clients give to their conversations, read on the machine of the session.

These files belong to the clients and can change with any update: they are read only, in bounded size and
time, and whatever is unexpected in them means "no title".
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import stat
import unicodedata
from collections.abc import Callable
from pathlib import Path
from typing import Any, BinaryIO

MAX_TITLE = 80
TITLE_HEADER = "X-Agent-Bus-Title"
_READ_BYTES = 256 * 1024
_LOCK_SECONDS = 0.02
_SESSION_ID = re.compile(r"[A-Za-z0-9_-]+")
# Invisible characters that change the direction of the text around them
_DIRECTION = {*"؜‎‏", *map(chr, range(0x202A, 0x202F)), *map(chr, range(0x2066, 0x206A))}


def one_line(value: object, limit: int) -> str:
    """Return a text on one line, without control characters, of at most `limit` characters."""
    if not isinstance(value, str):
        return ""
    line = " ".join(value[: limit * 20].split())
    text = "".join(c for c in line if unicodedata.category(c) not in ("Cc", "Cs") and c not in _DIRECTION).strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def clean_title(value: object) -> str:
    return one_line(value, MAX_TITLE)


def read_title(client_type: str, session_id: str, payload: dict[str, Any]) -> str:
    """Return the title of the conversation of a session, or "" when there is none or it cannot be read."""
    reader = _READERS.get(client_type)
    if reader is None or not _SESSION_ID.fullmatch(session_id):
        return ""
    try:
        return clean_title(reader(session_id, payload))
    except Exception:  # a title must never prevent the delivery of messages
        return ""


def _home(variable: str, default: str) -> Path:
    return Path(os.environ.get(variable) or Path.home() / default)


def _open(path: Path) -> BinaryIO:
    """Open a regular file: opening a pipe, for example, could wait forever."""
    descriptor = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_CLOEXEC)
    if not stat.S_ISREG(os.fstat(descriptor).st_mode):
        os.close(descriptor)
        raise OSError(f"not a regular file: {path}")
    return os.fdopen(descriptor, "rb")


def last_entries(path: Path, marker: str) -> list[dict[str, Any]]:
    """Return the JSON objects that contain a text, from the last one, in the last lines of a file."""
    with _open(path) as file:
        size = file.seek(0, os.SEEK_END)
        file.seek(max(0, size - _READ_BYTES))
        lines = file.read(_READ_BYTES).decode("utf-8", errors="replace").split("\n")
    entries = []
    for line in reversed(lines):
        if marker not in line:
            continue
        try:
            entry = json.loads(line)
        except ValueError:  # cut by the limit, or still being written
            continue
        if isinstance(entry, dict):
            entries.append(entry)
    return entries


def _claude(session_id: str, payload: dict[str, Any]) -> object:
    entries = last_entries(Path(payload["transcript_path"]), "-title")
    # Claude Code repeats both titles near the end of the file; the one that the user chose wins
    for kind, field in (("custom-title", "customTitle"), ("ai-title", "aiTitle")):
        for entry in entries:
            if entry.get("type") == kind:
                return entry.get(field)
    return ""


def _codex(session_id: str, payload: dict[str, Any]) -> object:
    for entry in last_entries(_home("CODEX_HOME", ".codex") / "session_index.jsonl", session_id):
        if entry.get("id") == session_id:
            return entry.get("thread_name")
    return ""


def _query(path: Path, sql: str, session_id: str) -> object:
    if not path.is_file():
        return ""
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=_LOCK_SECONDS)
    try:
        row = conn.execute(sql, (session_id,)).fetchone()
    finally:
        conn.close()
    return row[0] if row else ""


def _antigravity(session_id: str, payload: dict[str, Any]) -> object:
    sql = "SELECT title FROM conversation_summaries WHERE conversation_id = ?"
    for application in ("antigravity", "antigravity-cli"):
        path = Path.home() / ".gemini" / application / "conversation_summaries.db"
        if title := _query(path, sql, session_id):
            return title
    return ""


def _opencode(session_id: str, payload: dict[str, Any]) -> object:
    path = _home("XDG_DATA_HOME", ".local/share") / "opencode" / "opencode.db"
    return _query(path, "SELECT title FROM session_v2 WHERE id = ?", session_id)


def _copilot(session_id: str, payload: dict[str, Any]) -> object:
    """Read the `name` of `workspace.yaml`: text as is, between quotes, or in a block, on one or more lines."""
    path = _home("COPILOT_HOME", ".copilot") / "session-state" / session_id / "workspace.yaml"
    with _open(path) as file:
        text = file.read(_READ_BYTES).decode("utf-8", errors="replace")
    found = re.search(r"^name:(.*(?:\n(?:[ \t].*)?)*)", text, re.MULTILINE)
    value = " ".join(found[1].split()) if found else ""
    if value.startswith("'"):
        return value[1:].removesuffix("'").replace("''", "'")
    if value.startswith('"'):
        return json.loads(value)
    return re.sub(r"^[|>][-+0-9]*(?: |$)", "", value)


_READERS: dict[str, Callable[[str, dict[str, Any]], object]] = {
    "claude": _claude,
    "codex": _codex,
    "antigravity": _antigravity,
    "opencode": _opencode,
    "copilot-cli": _copilot,
    "copilot-vscode": _copilot,
}
