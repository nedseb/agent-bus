"""Which conversation a hook or a tool call belongs to: only what the client says, never a guess.

A session is one conversation of a client. Several can share one process of the client, and so one tool server.
"""

from __future__ import annotations

import contextlib
import os
import re
import time
from pathlib import Path
from typing import Any

from .address import build_address
from .clients import client_facts
from .config import DEFAULT_CONFIG_DIR, detect_ancestor_scope, has_ended, short_hostname

_MAX_SESSION_ID = 200
_ENDED_PROCESS_SECONDS = 86400.0


def session_address(client_type: str, session_id: str) -> str:
    """Return the address of a conversation of this machine (e.g. claude@host:1a2b3c4d), or ""."""
    return build_address(client_type, short_hostname(), session_id)


def hook_session(client_type: str, payload: dict[str, Any]) -> tuple[str, bool]:
    """Return the conversation of a hook, and whether a subagent of this conversation runs it."""
    given = payload.get("session_id") or payload.get("sessionId") or payload.get("conversationId")
    session_id = _valid_session_id(given)
    if client_type == "antigravity":
        root = _valid_session_id(payload.get("rootConversationId"))
        return (root, True) if root and root != session_id else (session_id, False)
    # `agent_type` alone is also given by a main conversation started with a chosen agent
    return session_id, client_type in ("claude", "codex") and bool(payload.get("agent_id"))


def call_session(client_type: str, arguments: dict[str, Any], call_meta: object) -> str:
    """Return the conversation that calls a tool, or "" when its client does not say it."""
    client = client_facts(client_type)
    given: list[object] = []
    if client.call_argument:
        given.append(arguments.get(client.call_argument))
    elif isinstance(call_meta, dict):
        given.extend(call_meta.get(key) for key in client.call_markers)
    # A conversation started in a terminal of another client inherits its variables: each client has its own
    if client.session_variable:
        given.append(os.environ.get(client.session_variable))
    return next((session_id for value in given if (session_id := _valid_session_id(value))), "")


def record_conversation(client_type: str, cfg: dict[str, Any], session_id: str, scope: str | None = None) -> None:
    """Remember which conversation a window shows, so that the watcher of the previous one stops."""
    client = client_facts(client_type)
    if not (client.one_at_a_time and client.watcher):
        return
    path = _window_file(client_type, cfg, detect_ancestor_scope(client_type) if scope is None else scope)
    if path is None or _read(path)[-1:] == [session_id]:
        return
    if not path.exists():
        _remove_ended_processes(path.parent)
    _write(path, session_id)


def window_conversation(client_type: str, cfg: dict[str, Any], scope: str) -> str:
    """Return the conversation that the process `scope` shows now, or nothing when it can have several, or is not known."""
    path = _window_file(client_type, cfg, scope)
    if path is None or not client_facts(client_type).one_at_a_time:
        return ""
    return (_read(path) or [""])[-1]


def _valid_session_id(value: object) -> str:
    text = value.strip() if isinstance(value, str) else ""
    return text if len(text) <= _MAX_SESSION_ID else ""


def _window_file(client_type: str, cfg: dict[str, Any], scope: str) -> Path | None:
    if not scope:
        return None
    name = "".join(ch if (ch.isalnum() or ch in "_-") else "_" for ch in scope)[:48]
    # The name that tool servers of the previous versions read
    return Path(cfg.get("config_dir") or DEFAULT_CONFIG_DIR) / f"agent_id_{client_type}_{name}.sessions"


def _read(path: Path) -> list[str]:
    try:
        return path.read_text(encoding="utf-8").split()
    except (OSError, UnicodeDecodeError):
        return []


def _write(path: Path, text: str) -> None:
    """Replace a file at once: a watcher may read it at the same time."""
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    with contextlib.suppress(OSError):
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_text(text + "\n", encoding="utf-8")
        temporary.replace(path)


def _remove_ended_processes(directory: Path) -> None:
    """Remove what was known of processes that ended.

    The delay protects the processes of a container that shares this folder: they cannot be seen from here.
    """
    if not Path("/proc/self/stat").exists():
        return
    with contextlib.suppress(OSError):
        for path in directory.glob("agent_id_*_pid_*"):
            found = re.search(r"_(pid_\d+(?:_\d+)?)\.(?:txt|sessions)$", path.name)
            if not found or time.time() - path.stat().st_mtime < _ENDED_PROCESS_SECONDS:
                continue
            if has_ended(found[1]):
                path.unlink(missing_ok=True)
