"""Configuration loading for agent-bus server, MCP client, and hooks."""

from __future__ import annotations

import hashlib
import json
import os
import socket
from pathlib import Path
from typing import Any

DEFAULT_CONFIG_DIR = Path.home() / ".config" / "agent-bus"
DEFAULT_DATA_DIR = Path.home() / ".local" / "share" / "agent-bus"
DEFAULT_CONFIG_PATH = DEFAULT_CONFIG_DIR / "config.json"
DEFAULT_TOKEN_PATH = DEFAULT_CONFIG_DIR / "token"
DEFAULT_DB_PATH = DEFAULT_DATA_DIR / "bus.db"
DEFAULT_URL = "http://127.0.0.1:8765"


def load_config(config_path: str | Path | None = None) -> dict[str, Any]:
    """Load configuration from JSON file and apply environment variable overrides."""
    path = Path(config_path or os.environ.get("AGENT_BUS_CONFIG") or DEFAULT_CONFIG_PATH).expanduser()

    cfg: dict[str, Any] = {}
    if path.is_file():
        try:
            cfg = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            cfg = {}

    url = os.environ.get("AGENT_BUS_URL") or cfg.get("url") or DEFAULT_URL
    token_file = Path(
        os.environ.get("AGENT_BUS_TOKEN_FILE") or cfg.get("token_file") or DEFAULT_TOKEN_PATH
    ).expanduser()

    token = os.environ.get("AGENT_BUS_TOKEN") or cfg.get("token") or ""
    if not token and token_file.is_file():
        try:
            token = token_file.read_text(encoding="utf-8").strip()
        except OSError:
            token = ""

    db_path = Path(os.environ.get("AGENT_BUS_DB") or cfg.get("db_path") or DEFAULT_DB_PATH).expanduser()

    ca_cert = os.environ.get("AGENT_BUS_CA_CERT") or cfg.get("ca_cert") or ""
    timeout = float(os.environ.get("AGENT_BUS_TIMEOUT") or cfg.get("timeout") or 3.0)
    agent_id = os.environ.get("AGENT_BUS_AGENT_ID") or cfg.get("agent_id") or ""

    return {
        "url": url.rstrip("/"),
        "token": token,
        "token_file": str(token_file),
        "db_path": str(db_path),
        "ca_cert": ca_cert,
        "timeout": timeout,
        "agent_id": agent_id,
        "wake_rules": cfg.get("wake_rules") or {},
        "share_titles": cfg.get("share_titles", True) is not False,
        "config_dir": str(path.parent),
    }


def short_hostname() -> str:
    """Return a clean short hostname."""
    return socket.gethostname().split(".")[0]


def default_agent_id(client_type: str = "agent") -> str:
    """Build a deterministic human-readable agent ID."""
    return f"{client_type}@{short_hostname()}"


def _proc_parent_and_comm(pid: int) -> tuple[int, str, str]:
    """Read (ppid, comm, starttime) from /proc/<pid>/stat on Linux."""
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
        # Format: "<pid> (<comm>) <state> <ppid> ... <starttime (field 22)>"
        lparen = stat.find("(")
        rparen = stat.rfind(")")
        if lparen == -1 or rparen == -1:
            return 0, "", ""
        comm = stat[lparen + 1 : rparen]
        rest = stat[rparen + 2 :].split()
        # rest[0] = state (field 3), rest[1] = ppid (field 4), rest[19] = starttime (field 22)
        ppid = int(rest[1]) if len(rest) > 1 else 0
        starttime = rest[19] if len(rest) > 19 else ""
        return ppid, comm, starttime
    except (OSError, ValueError, IndexError):
        return 0, "", ""


def _proc_arguments(pid: int) -> list[str]:
    """Read the command line of a process from /proc/<pid>/cmdline on Linux."""
    try:
        return Path(f"/proc/{pid}/cmdline").read_text(encoding="utf-8", errors="replace").split("\0")
    except OSError:
        return []


def _is_copilot_cli(pid: int, comm: str) -> bool:
    """Tell whether a process is the Copilot CLI, named `MainThread` in `/proc/<pid>/stat`.

    Only its command line says `copilot` (or `node …/copilot` when the CLI comes from npm).
    """
    if comm.lower() == "copilot":
        return True
    names = [os.path.basename(argument) for argument in _proc_arguments(pid)[:2]]
    return names[:1] == ["copilot"] or names == ["node", "copilot"]


def is_launched_by_vscode() -> bool:
    """Return True when the current process was spawned by VS Code's `copilot-runtime`.

    VS Code 1.150+ loads the unified `~/.copilot/mcp-config.json` and `~/.copilot/hooks/` files
    under a `copilot-runtime` process. A Copilot CLI started from a VS Code chat also has that
    process among its ancestors, so the closest of the two decides.
    """
    pid = os.getpid()
    visited: set[int] = set()
    for _ in range(32):
        if pid <= 1 or pid in visited:
            break
        visited.add(pid)
        ppid, comm, _ = _proc_parent_and_comm(pid)
        if comm.lower() == "copilot-runtime":
            return True
        if _is_copilot_cli(pid, comm):
            return False
        pid = ppid
    return False


def resolve_copilot_client(client_type: str) -> str:
    """Switch `copilot-cli` to `copilot-vscode` automatically when running under VS Code's `copilot-runtime`."""
    if client_type in ("copilot-cli", "copilot") and is_launched_by_vscode():
        return "copilot-vscode"
    return client_type


def detect_ancestor_scope(client_type: str) -> str:
    """Find the common host-agent ancestor process (e.g. `claude`) so MCP and hooks share one scope.

    Two Claude Code sessions in the same cwd have different parent `claude` PIDs,
    so keying local identity state by ancestor PID+starttime isolates them completely.
    """
    if os.environ.get("AGENT_BUS_SCOPE"):
        return os.environ["AGENT_BUS_SCOPE"].strip()

    if client_type == "claude":
        targets: tuple[str, ...] = ("claude",)
    elif client_type == "antigravity":
        targets = ("agy", "language_server", "antigravity")
    elif client_type == "codex":
        targets = ("codex",)
    elif client_type == "copilot-cli":
        targets = ()  # recognised by its command line, see _is_copilot_cli
    elif client_type == "copilot-vscode":
        targets = ("copilot-runtime",)
    elif client_type == "opencode":
        targets = ("opencode",)
    else:
        targets = (client_type,)

    pid = os.getpid()
    visited: set[int] = set()
    for _ in range(32):
        if pid <= 1 or pid in visited:
            break
        visited.add(pid)
        ppid, comm, starttime = _proc_parent_and_comm(pid)
        comm_low = comm.lower()
        found = any(t in comm_low for t in targets) and "agent-bus" not in comm_low
        if found or (client_type == "copilot-cli" and _is_copilot_cli(pid, comm)):
            return f"pid_{pid}_{starttime}" if starttime else f"pid_{pid}"
        pid = ppid
    return ""


def _scope_suffix(scope_key: str | None = None, cwd: str | Path | None = None) -> str:
    if scope_key:
        safe = "".join(ch if (ch.isalnum() or ch in ("_", "-")) else "_" for ch in scope_key)
        return "_" + safe[:48]
    if cwd:
        norm = str(Path(cwd).expanduser().resolve())
        return "_" + hashlib.sha256(norm.encode("utf-8")).hexdigest()[:10]
    return ""


def folder_name(cwd: str | Path) -> str:
    """Return the name of a working directory, or of the main repository for a git worktree."""
    path = Path(cwd)
    try:
        content = (path / ".git").read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):  # a repository (.git is a directory) or a plain folder
        return path.name
    if content.startswith("gitdir:"):
        gitdir = Path(os.path.normpath(path / content.removeprefix("gitdir:").strip()))
        if gitdir.parent.name == "worktrees" and gitdir.parent.parent.name == ".git":
            return gitdir.parent.parent.parent.name
    return path.name


def _state_file(
    client_type: str,
    config_dir: str | Path | None = None,
    cwd: str | Path | None = None,
    scope_key: str | None = None,
) -> Path:
    base = Path(config_dir) if config_dir else DEFAULT_CONFIG_DIR
    return base / f"agent_id_{client_type}{_scope_suffix(scope_key=scope_key, cwd=cwd)}.txt"


def session_agent_id(client_type: str, session_id: str) -> str:
    """Build a session-scoped readable agent ID (e.g. claude@host:1a2b3c4d).

    OpenCode session IDs start with `ses_` followed by a timestamp prefix and end with random
    characters, so taking the trailing 8 alphanumeric characters avoids collisions between
    sessions created close together (including subagents).
    """
    alnum = "".join(ch for ch in session_id if ch.isalnum())
    short_sid = alnum[-8:] if client_type == "opencode" else alnum[:8]
    if short_sid:
        return f"{client_type}@{short_hostname()}:{short_sid}"
    return default_agent_id(client_type)


def get_saved_agent_id(
    client_type: str,
    config_dir: str | Path | None = None,
    cwd: str | Path | None = None,
    scope_key: str | None = None,
    allow_unscoped: bool = True,
) -> str:
    """Read the last registered agent ID for this client type and scope."""
    candidates: list[Path] = []
    if scope_key:
        candidates.append(_state_file(client_type, config_dir, scope_key=scope_key))
    elif cwd:
        candidates.append(_state_file(client_type, config_dir, cwd=cwd))
    if allow_unscoped:
        candidates.append(_state_file(client_type, config_dir))
    for path in candidates:
        if path.is_file():
            try:
                value = path.read_text(encoding="utf-8").strip()
                if value:
                    return value
            except OSError:
                pass
    return ""


def save_agent_id(
    agent_id: str,
    client_type: str,
    config_dir: str | Path | None = None,
    cwd: str | Path | None = None,
    scope_key: str | None = None,
) -> None:
    """Persist the chosen agent ID scoped to the parent session process (or cwd fallback)."""
    path = _state_file(client_type, config_dir, cwd=cwd, scope_key=scope_key)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(agent_id.strip() + "\n", encoding="utf-8")
    except OSError:
        pass


def resolve_agent_id(
    client_type: str,
    cfg: dict[str, Any] | None = None,
    cwd: str | Path | None = None,
    session_id: str = "",
    scope_key: str | None = None,
) -> str:
    """Resolve the active agent ID from config/env, ancestor-scoped state, session_id, or default."""
    cfg = cfg or load_config()
    if cfg.get("agent_id"):
        return str(cfg["agent_id"])

    effective_scope = scope_key if scope_key is not None else detect_ancestor_scope(client_type)

    if session_id:
        # Prefer an explicit custom name saved for THIS exact session scope, never a global leftover
        saved_scoped = (
            get_saved_agent_id(
                client_type, cfg.get("config_dir"), cwd=cwd, scope_key=effective_scope, allow_unscoped=False
            )
            if (effective_scope or cwd)
            else ""
        )
        auto_prefix = f"{client_type}@{short_hostname()}:"
        if saved_scoped and not saved_scoped.startswith(auto_prefix):
            return saved_scoped
        aid = session_agent_id(client_type, session_id)
        if effective_scope or cwd:
            save_agent_id(
                aid,
                client_type,
                cfg.get("config_dir"),
                cwd=cwd,
                scope_key=effective_scope or None,
            )
        return aid

    saved = get_saved_agent_id(
        client_type,
        cfg.get("config_dir"),
        cwd=cwd,
        scope_key=effective_scope or None,
    )
    if saved:
        return saved
    return default_agent_id(client_type)
