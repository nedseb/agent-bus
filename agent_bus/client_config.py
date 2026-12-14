"""Edit the configuration files of the clients, so that they use agent-bus.

These files belong to the user: each function adds or replaces the agent-bus entries and keeps the rest.
`scripts/install-client.sh` runs this module as a command.
"""

from __future__ import annotations

import argparse
import json
import re
import tomllib
from pathlib import Path
from typing import Any


def _load(path: Path) -> dict[str, Any]:
    raw = path.read_text(encoding="utf-8").strip() if path.is_file() else ""
    data: dict[str, Any] = json.loads(raw) if raw else {}
    return data


def _save(path: Path, data: dict[str, Any]) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _set_server(path: Path, server: dict[str, Any]) -> None:
    config = _load(path)
    config.setdefault("mcpServers", {})["agent-bus"] = server
    _save(path, config)


def _set_hook(hooks: dict[str, Any], event: str, handler: dict[str, Any], matcher: str | None = None) -> None:
    """Replace our hook of this event, wherever it is, and keep the commands of other tools."""
    entries = hooks.setdefault(event, [])
    for entry in list(entries):
        handlers = entry.get("hooks", [])
        others = [h for h in handlers if not re.search(r"agent-bus-(call-)?hook", h.get("command", ""))]
        if len(others) == len(handlers):
            continue
        if others:
            entry["hooks"] = others
        else:
            entries.remove(entry)
    added: dict[str, Any] = {"hooks": [handler]}
    if matcher is not None:
        added["matcher"] = matcher
    entries.append(added)


def configure_bus(path: Path, url: str, token_file: str) -> None:
    """The configuration of agent-bus itself on this machine."""
    try:
        config = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    except json.JSONDecodeError:
        config = {}
    config["url"] = url.rstrip("/")
    config["token_file"] = token_file
    config.setdefault("timeout", 3.0)
    _save(path, config)
    path.chmod(0o600)
    print(f"[agent-bus] Client config saved: {path} (url={config['url']})")


def configure_antigravity(directory: Path, bin_dir: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    mcp_path = directory / "mcp_config.json"
    _set_server(mcp_path, {"command": str(bin_dir / "agent-bus-mcp"), "args": ["--client", "antigravity"]})

    # The start of each call to the model, and the end of the turn
    hooks_path = directory / "hooks.json"
    hooks = _load(hooks_path)
    hook = {"type": "command", "command": f"{bin_dir / 'agent-bus-hook'} --client antigravity", "timeout": 5}
    hooks["agent-bus-inbox"] = {"PreInvocation": [hook], "Stop": [hook]}
    _save(hooks_path, hooks)
    print(f"[agent-bus] Antigravity configured: {mcp_path} and {hooks_path}")


def configure_claude(home: Path, bin_dir: Path) -> None:
    claude_json = home / ".claude.json"
    settings_path = home / ".claude/settings.json"
    settings_path.parent.mkdir(parents=True, exist_ok=True)
    server = {"type": "stdio", "command": str(bin_dir / "agent-bus-mcp"), "args": ["--client", "claude"]}
    _set_server(claude_json, server)

    settings = _load(settings_path)
    hooks = settings.setdefault("hooks", {})
    hook = {"type": "command", "command": f"{bin_dir / 'agent-bus-hook'} --client claude", "timeout": 5}
    _set_hook(hooks, "SessionStart", hook)
    _set_hook(hooks, "UserPromptSubmit", hook)
    _set_hook(hooks, "PostToolUse", hook, matcher="*")
    _set_hook(hooks, "Stop", hook)
    # It writes the conversation in each call to our tools
    call_hook = {"type": "command", "command": str(bin_dir / "agent-bus-call-hook"), "timeout": 5}
    _set_hook(hooks, "PreToolUse", call_hook, matcher="mcp__agent-bus__.*")
    _save(settings_path, settings)
    print(f"[agent-bus] Claude Code configured: {claude_json} and {settings_path}")


def _codex_toml(text: str, bin_dir: Path) -> str:
    """Replace our server in config.toml, and turn the hooks on unless the user has chosen."""
    kept: list[str] = []
    ours = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            ours = stripped in ("[mcp_servers.agent-bus]", '[mcp_servers."agent-bus"]')
        if not ours:
            kept.append(line)
    new = "\n".join(kept).rstrip()

    if "hooks" not in (tomllib.loads(new).get("features") or {}):
        if re.search(r"(?m)^\[features\]\s*$", new):
            new = re.sub(r"(?m)^(\[features\]\s*)$", r"\1\nhooks = true", new, count=1)
        else:
            new += "\n\n" if new else ""
            new += "[features]\nhooks = true"

    new += (
        "\n\n[mcp_servers.agent-bus]\n"
        f'command = "{bin_dir / "agent-bus-mcp"}"\n'
        'args = ["--client", "codex"]\n'
        "startup_timeout_sec = 10\n"
        "tool_timeout_sec = 60\n"
    )
    tomllib.loads(new)  # never write a file that Codex cannot read
    return new


def configure_codex(directory: Path, bin_dir: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    toml_path = directory / "config.toml"
    text = toml_path.read_text(encoding="utf-8") if toml_path.is_file() else ""
    toml_path.write_text(_codex_toml(text, bin_dir), encoding="utf-8")

    hooks_path = directory / "hooks.json"
    config = _load(hooks_path)
    hooks = config.setdefault("hooks", {})

    def hook(label: str) -> dict[str, Any]:
        # Codex shows statusMessage as the hook name in /hooks. Changing it requires trusting the hook again.
        command = f"{bin_dir / 'agent-bus-hook'} --client codex"
        return {"type": "command", "command": command, "timeout": 5, "statusMessage": label}

    _set_hook(hooks, "UserPromptSubmit", hook("agent-bus: messages at turn start"))
    _set_hook(hooks, "PostToolUse", hook("agent-bus: messages during work"), matcher="*")
    _set_hook(hooks, "Stop", hook("agent-bus: session idle"))
    _save(hooks_path, config)
    print(f"[agent-bus] Codex configured: {toml_path} and {hooks_path}")


def configure_copilot(directory: Path, bin_dir: Path) -> None:
    """Copilot CLI and VS Code share these files: the commands find out which one runs them."""
    (directory / "hooks").mkdir(parents=True, exist_ok=True)
    mcp_path = directory / "mcp-config.json"
    server = {
        "type": "local",
        "command": str(bin_dir / "agent-bus-mcp"),
        "args": ["--client", "copilot-cli"],
        "tools": ["*"],
    }
    _set_server(mcp_path, server)

    def hook(event: str, **matcher: str) -> list[dict[str, Any]]:
        command = f"{bin_dir / 'agent-bus-hook'} --client copilot-cli --event {event}"
        return [{"type": "command", "bash": command, **matcher, "timeoutSec": 5}]

    # userPromptSubmitted only marks the session busy (Copilot CLI drops its output);
    # sessionStart and postToolUse deliver the unread messages. This file is ours alone.
    hooks_path = directory / "hooks/agent-bus.json"
    hooks = {
        "sessionStart": hook("sessionStart"),
        "userPromptSubmitted": hook("userPromptSubmitted"),
        "postToolUse": hook("postToolUse", matcher=".*"),
        "agentStop": hook("agentStop"),
    }
    _save(hooks_path, {"version": 1, "hooks": hooks})
    print(f"[agent-bus] Copilot (CLI / VS Code) configured: {mcp_path} and {hooks_path}")


def configure_opencode(directory: Path, bin_dir: Path) -> None:
    """OpenCode accepts comments in its file: what we cannot read is left as it is, with what to add."""
    path = directory / "opencode.json"
    plugin = directory / "plugins/agent-bus.js"
    server = {"type": "local", "command": [str(bin_dir / "agent-bus-mcp"), "--client", "opencode"]}
    to_add = json.dumps({"agent-bus": server}, ensure_ascii=False)
    raw = path.read_text(encoding="utf-8").strip() if path.is_file() else ""
    try:
        config = json.loads(raw) if raw else {}
    except json.JSONDecodeError:
        print(f"[agent-bus] WARNING: {path} is not strict JSON (e.g. JSONC with comments); left untouched.")
        print(f'  Add under "mcp": {to_add}')
        print(f"[agent-bus] OpenCode plugin installed: {plugin}")
        return
    if not isinstance(config, dict):
        print(f"[agent-bus] WARNING: {path} is not a JSON object; left untouched.")
        print(f'  Add under "mcp": {to_add}')
        return

    servers = config.setdefault("mcp", {})
    if isinstance(servers, dict):
        servers["agent-bus"] = server
        _save(path, config)
    else:
        print(f"[agent-bus] WARNING: 'mcp' in {path} is not a JSON object; left untouched.")
        print(f'  Set under "mcp": {to_add}')
    print(f"[agent-bus] OpenCode configured: {path} and {plugin}")


CLIENTS = {
    "antigravity": configure_antigravity,
    "claude": configure_claude,
    "codex": configure_codex,
    "copilot": configure_copilot,
    "opencode": configure_opencode,
}


def main() -> None:
    parser = argparse.ArgumentParser(description="Edit the configuration files of a client")
    commands = parser.add_subparsers(dest="command", required=True)
    bus = commands.add_parser("bus")
    bus.add_argument("path", type=Path)
    bus.add_argument("url")
    bus.add_argument("token_file")
    for name in CLIENTS:
        client = commands.add_parser(name)
        client.add_argument("directory", type=Path)
        client.add_argument("bin_dir", type=Path)
    args = parser.parse_args()
    if args.command == "bus":
        configure_bus(args.path, args.url, args.token_file)
    else:
        CLIENTS[args.command](args.directory, args.bin_dir)
