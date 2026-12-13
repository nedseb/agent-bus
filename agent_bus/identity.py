"""Which session a hook or a tool call belongs to, and the name that it carries on the bus.

A session is one conversation of a client. Several can share one process of the client, and so one
tool server. A hook always knows its conversation. A tool call knows it when the client says so.
"""

from __future__ import annotations

import contextlib
import hashlib
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import (
    DEFAULT_CONFIG_DIR,
    _proc_parent_and_comm,
    detect_ancestor_scope,
    load_config,
    short_hostname,
)

# Where each client names the conversation in the `_meta` of a tool call. The main conversation comes
# first: a subagent works under its name.
_CALL_MARKERS = {
    "codex": ("sessionId", "threadId"),
    "antigravity": ("antigravity.google/root_conversation_id", "antigravity.google/conversation_id"),
    "opencode": ("ai.opencode/sessionID",),
}
# Clients that start one tool server for each conversation, and name it in the environment. The programs
# that they start inherit the variable: it says nothing about another client.
_ENVIRONMENT_MARKERS = {
    "claude": "CLAUDE_CODE_SESSION_ID",
    "copilot-cli": "COPILOT_AGENT_SESSION_ID",
    "copilot-vscode": "COPILOT_AGENT_SESSION_ID",
}
# One process of these clients has one conversation at a time: the last hook knows it better than the
# environment, which does not follow /clear. All the chats of VS Code share one process.
_ONE_AT_A_TIME = ("claude", "copilot-cli")

_MAX_SESSION_ID = 200
_MAX_LISTED = 200
_ENDED_PROCESS_SECONDS = 86400.0


@dataclass(frozen=True)
class Identity:
    """`session_id` is empty when it is not known. `identified` is false when it could be one of several.

    `chosen` says that this conversation chose its name with `bus_register`.
    """

    agent_id: str
    session_id: str = ""
    identified: bool = True
    chosen: bool = False


def default_agent_id(client_type: str = "agent") -> str:
    """Build the plain name of a client, for a session that is not known."""
    return f"{client_type}@{short_hostname()}"


def session_agent_id(client_type: str, session_id: str) -> str:
    """Build the automatic name of a session (e.g. claude@host:1a2b3c4d).

    The identifiers of OpenCode and Codex start with their creation time: two conversations started within
    a minute, or a conversation and its subagents, share their first characters. The last ones are random.
    """
    alnum = "".join(ch for ch in session_id if ch.isalnum())
    short_sid = alnum[-8:] if client_type in ("opencode", "codex") else alnum[:8]
    if short_sid:
        return f"{client_type}@{short_hostname()}:{short_sid}"
    return default_agent_id(client_type)


def names_of_session(client_type: str, session_id: str, current: str) -> list[str]:
    """Return the names under which a wake-up may have been queued for a session, its current one first."""
    names = [current, session_agent_id(client_type, session_id)]
    if client_type == "codex" and len(session_id) >= 8:
        names.append(f"{default_agent_id(client_type)}:{session_id[:8]}")  # its automatic name up to version 1.11.4
    return names


def hook_session(client_type: str, payload: dict[str, Any]) -> tuple[str, bool]:
    """Return the conversation of a hook, and whether a subagent of this conversation runs it."""
    session_id = str(payload.get("session_id") or payload.get("sessionId") or payload.get("conversationId") or "")
    session_id = session_id.strip()
    if client_type == "antigravity":
        root = _valid_session_id(payload.get("rootConversationId"))
        return (root, True) if root and root != session_id else (session_id, False)
    # `agent_type` alone is also given by a main conversation started with a chosen agent
    return session_id, client_type in ("claude", "codex") and bool(payload.get("agent_id"))


def resolve_agent_id(
    client_type: str,
    cfg: dict[str, Any] | None = None,
    cwd: str | Path | None = None,
    session_id: str = "",
    scope_key: str | None = None,
) -> str:
    """Return the name of the session `session_id`, and remember that it runs in this process.

    Without `session_id`, return the name of the session that runs this program.
    """
    cfg = cfg or load_config()
    if not session_id:
        return identify_caller(client_type, cfg, cwd=cwd, scope_key=scope_key).agent_id
    if cfg.get("agent_id"):
        return str(cfg["agent_id"])
    process = _Process(client_type, cfg, cwd, scope_key)
    seen = process.sessions()
    name = _chosen_name(client_type, cfg, session_id)
    if not name and not seen and (name := process.name()):
        # Chosen before the first hook, when the conversation was not known yet
        if _is_automatic(client_type, name):
            name = ""
        else:
            _write(_name_file(client_type, cfg, session_id), name)
    name = name or session_agent_id(client_type, session_id)
    process.record(session_id, name, seen)
    return name


def identify_caller(
    client_type: str,
    cfg: dict[str, Any],
    *,
    cwd: str | Path | None = None,
    scope_key: str | None = None,
    call_meta: object = None,
) -> Identity:
    """Return the session that calls a tool, or that runs this program. `call_meta` is the `_meta` of the call."""
    process = _Process(client_type, cfg, cwd, scope_key)
    session_id, identified = _caller_session(client_type, process, call_meta)
    if cfg.get("agent_id"):
        return Identity(str(cfg["agent_id"]), session_id)
    if session_id:
        chosen = _chosen_name(client_type, cfg, session_id)
        return Identity(chosen or session_agent_id(client_type, session_id), session_id, chosen=bool(chosen))
    if not identified:
        return Identity(default_agent_id(client_type), identified=False)
    return Identity(process.name() or default_agent_id(client_type))


def choose_name(
    name: str,
    caller: Identity,
    client_type: str,
    cfg: dict[str, Any],
    *,
    cwd: str | Path | None = None,
    scope_key: str | None = None,
) -> None:
    """Keep the name that a session chose, even after its client restarts."""
    if caller.session_id:
        _write(_name_file(client_type, cfg, caller.session_id), name)
    else:
        _Process(client_type, cfg, cwd, scope_key).rename(name)


def has_chosen_name(client_type: str, cfg: dict[str, Any], session_id: str) -> bool:
    """Tell whether a conversation uses a name that it chose, which belongs to no other."""
    return bool(session_id) and not cfg.get("agent_id") and bool(_chosen_name(client_type, cfg, session_id))


def forget_name(client_type: str, cfg: dict[str, Any], session_id: str) -> None:
    """Give a conversation its automatic name again, because another session took the one that it had chosen."""
    with contextlib.suppress(OSError):
        _name_file(client_type, cfg, session_id).unlink()


def _caller_session(client_type: str, process: _Process, call_meta: object) -> tuple[str, bool]:
    if isinstance(call_meta, dict):
        for key in _CALL_MARKERS.get(client_type, ()):
            if session_id := _valid_session_id(call_meta.get(key)):
                return session_id, True
    seen = process.sessions()
    from_environment = _valid_session_id(os.environ.get(_ENVIRONMENT_MARKERS.get(client_type, "")))
    # A process that is not found is only known by its folder, which several windows can share
    last_hook_is_certain = client_type in _ONE_AT_A_TIME and bool(seen) and process.is_known
    if from_environment and not last_hook_is_certain:
        return from_environment, True
    if client_type in _ENVIRONMENT_MARKERS:  # an older version, which does not set the variable
        return (seen[-1] if seen else ""), True
    if len(seen) > 1:
        return "", False
    return (seen[0] if seen else ""), True


def _valid_session_id(value: object) -> str:
    text = value.strip() if isinstance(value, str) else ""
    return text if len(text) <= _MAX_SESSION_ID else ""


def _is_automatic(client_type: str, name: str) -> bool:
    letters = "0-9A-Za-z" if client_type == "opencode" else "0-9a-f"
    prefix = re.escape(default_agent_id(client_type))
    return re.fullmatch(rf"{prefix}(:[{letters}]{{8}})?", name) is not None


class _Process:
    """What is known of the process of the client, or of the folder when this process is not found.

    The first file holds only a name: tool servers of the previous versions still read it.
    """

    def __init__(self, client_type: str, cfg: dict[str, Any], cwd: str | Path | None, scope_key: str | None) -> None:
        self.client_type = client_type
        scope = scope_key if scope_key is not None else detect_ancestor_scope(client_type)
        self.is_known = bool(scope)
        if scope:
            suffix = "_" + "".join(ch if (ch.isalnum() or ch in "_-") else "_" for ch in scope)[:48]
        elif cwd:
            folder = str(Path(cwd).expanduser().resolve())
            suffix = "_" + hashlib.sha256(folder.encode("utf-8")).hexdigest()[:10]
        else:
            suffix = ""
        self._has_place = bool(suffix)
        self._name_path = _config_dir(cfg) / f"agent_id_{client_type}{suffix}.txt"
        self._sessions_path = self._name_path.with_suffix(".sessions")

    def name(self) -> str:
        return _read(self._name_path)

    def rename(self, name: str) -> None:
        if not self._name_path.exists():
            _remove_ended_processes(self._name_path.parent)
        _write(self._name_path, name)

    def sessions(self) -> list[str]:
        """The conversations that ran a hook here, the last one at the end."""
        return _read(self._sessions_path).splitlines() if self._has_place else []

    def record(self, session_id: str, name: str, seen: list[str]) -> None:
        if not self._has_place:
            return
        if self.name() != name:
            self.rename(name)
        last_one_matters = self.client_type in _ENVIRONMENT_MARKERS
        if seen[-1:] == [session_id] or (session_id in seen and not last_one_matters):
            return
        if len(seen) >= _MAX_LISTED:
            kept = [s for s in dict.fromkeys(reversed(seen)) if s != session_id][: _MAX_LISTED // 2]
            _write(self._sessions_path, "\n".join([*reversed(kept), session_id]))
            return
        # Hooks of two conversations can run at the same time: adding a line loses neither
        with contextlib.suppress(OSError), self._sessions_path.open("a", encoding="utf-8") as lines:
            lines.write(session_id + "\n")


def _config_dir(cfg: dict[str, Any]) -> Path:
    return Path(cfg.get("config_dir") or DEFAULT_CONFIG_DIR)


def _name_file(client_type: str, cfg: dict[str, Any], session_id: str) -> Path:
    digest = hashlib.sha256(session_id.encode("utf-8")).hexdigest()[:16]
    return _config_dir(cfg) / "names" / f"{client_type}_{digest}.txt"


def _chosen_name(client_type: str, cfg: dict[str, Any], session_id: str) -> str:
    return _read(_name_file(client_type, cfg, session_id))


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return ""


def _write(path: Path, text: str) -> None:
    """Replace a file at once: another hook may read it at the same time."""
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    with contextlib.suppress(OSError):
        path.parent.mkdir(parents=True, exist_ok=True)
        with temporary.open("w", encoding="utf-8") as file:
            file.write(text.strip() + "\n")
        temporary.replace(path)


def _remove_ended_processes(directory: Path) -> None:
    """Remove what was known of processes that ended.

    The delay protects the processes of a container that shares this folder: they cannot be seen from here.
    """
    if not Path("/proc/self/stat").exists():
        return
    with contextlib.suppress(OSError):
        for path in directory.glob("agent_id_*_pid_*"):
            found = re.search(r"_pid_(\d+)(?:_(\d+))?\.(?:txt|sessions)$", path.name)
            if not found or time.time() - path.stat().st_mtime < _ENDED_PROCESS_SECONDS:
                continue
            pid, started = int(found[1]), found[2] or ""
            if not Path(f"/proc/{pid}").exists() or (started and _proc_parent_and_comm(pid)[2] != started):
                path.unlink(missing_ok=True)
