#!/usr/bin/env bash
set -euo pipefail

# Configure Antigravity, Claude Code, Codex, Copilot (CLI / VS Code), and/or OpenCode on a machine to use agent-bus (MCP + hooks).
# Usage:
#   ./scripts/install-client.sh --url https://<host>.<tailnet>.ts.net:8765 [--token <TOKEN>] [--only antigravity|claude|codex|copilot-cli|copilot-vscode|opencode] [--with-wake]

URL=""
TOKEN=""
ONLY=""
WITH_WAKE=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --url) URL="$2"; shift 2 ;;
    --token) TOKEN="$2"; shift 2 ;;
    --only) ONLY="$2"; shift 2 ;;
    --with-wake) WITH_WAKE=1; shift ;;
    -h|--help)
      sed -n '3,6p' "$0"
      exit 0
      ;;
    *) echo "Unknown option: $1" >&2; exit 1 ;;
  esac
done

REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
BIN_DIR="$HOME/.local/bin"
CFG_DIR="$HOME/.config/agent-bus"
TOKEN_FILE="$CFG_DIR/token"
CONFIG_FILE="$CFG_DIR/config.json"

mkdir -p "$BIN_DIR" "$CFG_DIR"
chmod 700 "$CFG_DIR"

for cmd in agent-bus-server agent-bus-mcp agent-bus-hook agent-bus-watch agent-bus-wake agent-bus-status agent-bus-open agent-bus-vscode-wake; do
  chmod +x "$REPO_DIR/bin/$cmd"
  ln -sfn "$REPO_DIR/bin/$cmd" "$BIN_DIR/$cmd"
done

if [[ -n "$TOKEN" ]]; then
  printf '%s\n' "$TOKEN" > "$TOKEN_FILE"
  chmod 600 "$TOKEN_FILE"
elif [[ ! -f "$TOKEN_FILE" ]]; then
  echo "Error: pass --token <TOKEN> or create $TOKEN_FILE first." >&2
  exit 1
fi

if [[ -z "$URL" ]]; then
  if [[ -f "$CONFIG_FILE" ]]; then
    URL="$(python3 -c "import json; print(json.load(open('$CONFIG_FILE')).get('url', 'http://127.0.0.1:8765'))")"
  else
    URL="http://127.0.0.1:8765"
  fi
fi

python3 - "$CONFIG_FILE" "$URL" "$TOKEN_FILE" <<'PY'
import json, os, sys
from pathlib import Path

cfg_path = Path(sys.argv[1])
url = sys.argv[2].rstrip("/")
token_file = sys.argv[3]

cfg = {}
if cfg_path.is_file():
    try:
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        cfg = {}

cfg["url"] = url
cfg["token_file"] = token_file
cfg.setdefault("timeout", 3.0)
cfg_path.write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
os.chmod(cfg_path, 0o600)
print(f"[agent-bus] Client config saved: {cfg_path} (url={url})")
PY

# 1. Configure Antigravity (~/.gemini/config/mcp_config.json + hooks.json)
if [[ -z "$ONLY" || "$ONLY" == "antigravity" ]]; then
  python3 - "$HOME/.gemini/config" "$BIN_DIR" <<'PY'
import json, sys
from pathlib import Path

agy_dir = Path(sys.argv[1])
bin_dir = Path(sys.argv[2])
agy_dir.mkdir(parents=True, exist_ok=True)

def load_json_or_empty(path: Path) -> dict:
    if not path.is_file():
        return {}
    raw = path.read_text(encoding="utf-8").strip()
    return json.loads(raw) if raw else {}

# MCP config
mcp_path = agy_dir / "mcp_config.json"
mcp = load_json_or_empty(mcp_path)
mcp.setdefault("mcpServers", {})["agent-bus"] = {
    "command": str(bin_dir / "agent-bus-mcp"),
    "args": ["--client", "antigravity"],
}
mcp_path.write_text(json.dumps(mcp, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

# Hooks config: the start of each call to the model, and the end of the turn
hooks_path = agy_dir / "hooks.json"
hooks = load_json_or_empty(hooks_path)
hook = {
    "type": "command",
    "command": f"{bin_dir / 'agent-bus-hook'} --client antigravity",
    "timeout": 5,
}
hooks["agent-bus-inbox"] = {"PreInvocation": [hook], "Stop": [hook]}
hooks_path.write_text(json.dumps(hooks, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
print(f"[agent-bus] Antigravity configured: {mcp_path} and {hooks_path}")
PY
  # Install /bus-watch skill for Antigravity
  mkdir -p "$HOME/.gemini/config/skills/bus-watch"
  cp "$REPO_DIR/config/bus-watch.md" "$HOME/.gemini/config/skills/bus-watch/SKILL.md"
  echo "[agent-bus] Antigravity skill installed: $HOME/.gemini/config/skills/bus-watch/SKILL.md"
fi

# 2. Configure Claude Code (~/.claude.json + ~/.claude/settings.json)
if [[ -z "$ONLY" || "$ONLY" == "claude" ]]; then
  python3 - "$HOME/.claude.json" "$HOME/.claude/settings.json" "$BIN_DIR" <<'PY'
import json, sys
from pathlib import Path

claude_json = Path(sys.argv[1])
settings_json = Path(sys.argv[2])
bin_dir = Path(sys.argv[3])
settings_json.parent.mkdir(parents=True, exist_ok=True)

def load_json_or_empty(path: Path) -> dict:
    if not path.is_file():
        return {}
    raw = path.read_text(encoding="utf-8").strip()
    return json.loads(raw) if raw else {}

# User-level MCP server in ~/.claude.json
cj = load_json_or_empty(claude_json)
cj.setdefault("mcpServers", {})["agent-bus"] = {
    "type": "stdio",
    "command": str(bin_dir / "agent-bus-mcp"),
    "args": ["--client", "claude"],
}
claude_json.write_text(json.dumps(cj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

# Hooks in ~/.claude/settings.json (UserPromptSubmit + PostToolUse)
st = load_json_or_empty(settings_json)
hooks = st.setdefault("hooks", {})
hook_cmd = f"{bin_dir / 'agent-bus-hook'} --client claude"

def upsert_hook(event_name: str, matcher: str | None = None) -> None:
    entries = hooks.setdefault(event_name, [])
    # Remove any previous agent-bus-hook entry to keep idempotent
    for e in list(entries):
        others = [h for h in e.get("hooks", []) if "agent-bus-hook" not in h.get("command", "")]
        if len(others) == len(e.get("hooks", [])):
            continue
        if others:
            e["hooks"] = others  # the entry is shared with another tool: keep its commands
        else:
            entries.remove(e)
    entry = {"hooks": [{"type": "command", "command": hook_cmd, "timeout": 5}]}
    if matcher is not None:
        entry["matcher"] = matcher
    entries.append(entry)

upsert_hook("UserPromptSubmit")
upsert_hook("PostToolUse", matcher="*")
upsert_hook("Stop")

settings_json.write_text(json.dumps(st, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
print(f"[agent-bus] Claude Code configured: {claude_json} and {settings_json}")
PY
  # Install /bus-watch slash command for Claude Code
  mkdir -p "$HOME/.claude/commands"
  cp "$REPO_DIR/config/bus-watch.md" "$HOME/.claude/commands/bus-watch.md"
  echo "[agent-bus] Claude Code command installed: $HOME/.claude/commands/bus-watch.md"
fi

# 3. Configure Codex (~/.codex/config.toml + ~/.codex/hooks.json + skill)
if [[ -z "$ONLY" || "$ONLY" == "codex" ]]; then
  python3 - "$HOME/.codex" "$BIN_DIR" <<'PY'
import json, re, sys, tomllib
from pathlib import Path

codex_dir = Path(sys.argv[1])
bin_dir = Path(sys.argv[2])
codex_dir.mkdir(parents=True, exist_ok=True)

# 3a. Upsert [mcp_servers.agent-bus] and [features] hooks = true in ~/.codex/config.toml
toml_path = codex_dir / "config.toml"
text = toml_path.read_text(encoding="utf-8") if toml_path.is_file() else ""

# Remove existing [mcp_servers.agent-bus] table if present (idempotent)
lines = text.splitlines()
filtered: list[str] = []
skip = False
for line in lines:
    stripped = line.strip()
    if stripped.startswith("[") and stripped.endswith("]"):
        if stripped in ("[mcp_servers.agent-bus]", '[mcp_servers."agent-bus"]'):
            skip = True
            continue
        if skip:
            skip = False
    if not skip:
        filtered.append(line)

new_text = "\n".join(filtered).rstrip()

# Ensure [features] has hooks = true if not already configured
parsed_before = tomllib.loads(new_text) if new_text.strip() else {}
if "hooks" not in (parsed_before.get("features") or {}):
    if re.search(r"(?m)^\[features\]\s*$", new_text):
        new_text = re.sub(r"(?m)^(\[features\]\s*)$", r"\1\nhooks = true", new_text, count=1)
    else:
        if new_text:
            new_text += "\n\n"
        new_text += "[features]\nhooks = true"

mcp_cmd = str(bin_dir / "agent-bus-mcp")
mcp_block = (
    "[mcp_servers.agent-bus]\n"
    f'command = "{mcp_cmd}"\n'
    'args = ["--client", "codex"]\n'
    "startup_timeout_sec = 10\n"
    "tool_timeout_sec = 60\n"
)
if new_text:
    new_text = new_text + "\n\n" + mcp_block
else:
    new_text = mcp_block

# Validate TOML strictly before writing
tomllib.loads(new_text)
toml_path.write_text(new_text, encoding="utf-8")

# 3b. Upsert hooks in ~/.codex/hooks.json
hooks_path = codex_dir / "hooks.json"
raw_h = hooks_path.read_text(encoding="utf-8").strip() if hooks_path.is_file() else ""
hj = json.loads(raw_h) if raw_h else {}
hooks = hj.setdefault("hooks", {})
hook_cmd = f"{bin_dir / 'agent-bus-hook'} --client codex"

# Codex shows statusMessage as the hook name in /hooks. Changing it requires trusting the hook again.
def upsert_hook(event_name: str, label: str, matcher: str | None = None) -> None:
    entries = hooks.setdefault(event_name, [])
    for e in list(entries):
        others = [h for h in e.get("hooks", []) if "agent-bus-hook" not in h.get("command", "")]
        if len(others) == len(e.get("hooks", [])):
            continue
        if others:
            e["hooks"] = others  # the entry is shared with another tool: keep its commands
        else:
            entries.remove(e)
    entry = {
        "hooks": [
            {"type": "command", "command": hook_cmd, "timeout": 5, "statusMessage": label}
        ]
    }
    if matcher is not None:
        entry["matcher"] = matcher
    entries.append(entry)

upsert_hook("UserPromptSubmit", "agent-bus: messages at turn start")
upsert_hook("PostToolUse", "agent-bus: messages during work", matcher="*")
upsert_hook("Stop", "agent-bus: session idle")
hooks_path.write_text(json.dumps(hj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

print(f"[agent-bus] Codex configured: {toml_path} and {hooks_path}")
PY
  mkdir -p "$HOME/.codex/skills/bus-watch"
  cp "$REPO_DIR/config/bus-watch.md" "$HOME/.codex/skills/bus-watch/SKILL.md"
  echo "[agent-bus] Codex skill installed: $HOME/.codex/skills/bus-watch/SKILL.md"
fi

# 4. Configure GitHub Copilot (CLI and VS Code 1.150+ unified runtime: $COPILOT_HOME/mcp-config.json + $COPILOT_HOME/hooks/agent-bus.json)
# Both runtimes share these files; agent-bus-mcp and agent-bus-hook automatically switch from
# `copilot-cli` to `copilot-vscode` when spawned under VS Code's `copilot-runtime`.
if [[ -z "$ONLY" || "$ONLY" == "copilot-cli" || "$ONLY" == "copilot-vscode" ]]; then
  python3 - "${COPILOT_HOME:-$HOME/.copilot}" "$BIN_DIR" <<'PY'
import json, sys
from pathlib import Path

copilot_dir = Path(sys.argv[1])
bin_dir = Path(sys.argv[2])
hooks_dir = copilot_dir / "hooks"
hooks_dir.mkdir(parents=True, exist_ok=True)

def load_json_or_empty(path: Path) -> dict:
    if not path.is_file():
        return {}
    raw = path.read_text(encoding="utf-8").strip()
    return json.loads(raw) if raw else {}

# 4a. Upsert agent-bus MCP server in $COPILOT_HOME/mcp-config.json
mcp_path = copilot_dir / "mcp-config.json"
mcp = load_json_or_empty(mcp_path)
mcp.setdefault("mcpServers", {})["agent-bus"] = {
    "type": "local",
    "command": str(bin_dir / "agent-bus-mcp"),
    "args": ["--client", "copilot-cli"],
    "tools": ["*"],
}
mcp_path.write_text(json.dumps(mcp, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

# 4b. Write dedicated hook file $COPILOT_HOME/hooks/agent-bus.json
# Note: userPromptSubmitted only marks the session busy (its output is dropped by Copilot CLI);
# sessionStart and postToolUse deliver unread messages via additionalContext.
hooks_path = hooks_dir / "agent-bus.json"
hook_bin = bin_dir / "agent-bus-hook"
hooks_doc = {
    "version": 1,
    "hooks": {
        "sessionStart": [
            {
                "type": "command",
                "bash": f"{hook_bin} --client copilot-cli --event sessionStart",
                "timeoutSec": 5,
            }
        ],
        "userPromptSubmitted": [
            {
                "type": "command",
                "bash": f"{hook_bin} --client copilot-cli --event userPromptSubmitted",
                "timeoutSec": 5,
            }
        ],
        "postToolUse": [
            {
                "type": "command",
                "bash": f"{hook_bin} --client copilot-cli --event postToolUse",
                "matcher": ".*",
                "timeoutSec": 5,
            }
        ],
        "agentStop": [
            {
                "type": "command",
                "bash": f"{hook_bin} --client copilot-cli --event agentStop",
                "timeoutSec": 5,
            }
        ],
    },
}
hooks_path.write_text(json.dumps(hooks_doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
print(f"[agent-bus] Copilot (CLI / VS Code) configured: {mcp_path} and {hooks_path}")
PY
  if [[ "$ONLY" == "copilot-vscode" ]] || command -v code >/dev/null; then
    "$REPO_DIR/scripts/install-vscode-extension.sh"
  fi
fi

# 5. Configure OpenCode ($OPENCODE_CONFIG_DIR/opencode.json + plugins/agent-bus.js)
if [[ -z "$ONLY" || "$ONLY" == "opencode" ]]; then
  OPENCODE_DIR="${OPENCODE_CONFIG_DIR:-${XDG_CONFIG_HOME:-$HOME/.config}/opencode}"
  mkdir -p "$OPENCODE_DIR/plugins"
  cp "$REPO_DIR/config/opencode-plugin.js" "$OPENCODE_DIR/plugins/agent-bus.js"
  python3 - "$OPENCODE_DIR" "$BIN_DIR" <<'PY'
import json, sys
from pathlib import Path

oc_dir = Path(sys.argv[1])
bin_dir = Path(sys.argv[2])
cfg_path = oc_dir / "opencode.json"
mcp_entry = {
    "type": "local",
    "command": [str(bin_dir / "agent-bus-mcp"), "--client", "opencode"],
}

if cfg_path.is_file():
    raw = cfg_path.read_text(encoding="utf-8").strip()
    if raw:
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            print(f"[agent-bus] WARNING: {cfg_path} is not strict JSON (e.g. JSONC with comments); left untouched.")
            print('  Add under "mcp": ' + json.dumps({"agent-bus": mcp_entry}, ensure_ascii=False))
            print(f"[agent-bus] OpenCode plugin installed: {oc_dir / 'plugins/agent-bus.js'}")
            sys.exit(0)
        if not isinstance(data, dict):
            print(f"[agent-bus] WARNING: {cfg_path} is not a JSON object; left untouched.")
            print('  Add under "mcp": ' + json.dumps({"agent-bus": mcp_entry}, ensure_ascii=False))
            sys.exit(0)
    else:
        data = {}
else:
    data = {}

mcp = data.setdefault("mcp", {})
if isinstance(mcp, dict):
    mcp["agent-bus"] = mcp_entry
    cfg_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
else:
    print(f"[agent-bus] WARNING: 'mcp' in {cfg_path} is not a JSON object; left untouched.")
    print('  Set under "mcp": ' + json.dumps({"agent-bus": mcp_entry}, ensure_ascii=False))

print(f"[agent-bus] OpenCode configured: {cfg_path} and {oc_dir / 'plugins/agent-bus.js'}")
PY
fi

# 6. Optional: install systemd --user wake daemon for idle Claude Code, Codex and Copilot CLI sessions
if [[ "$WITH_WAKE" -eq 1 ]]; then
  SYSTEMD_DIR="$HOME/.config/systemd/user"
  mkdir -p "$SYSTEMD_DIR"
  cat > "$SYSTEMD_DIR/agent-bus-wake.service" <<EOF
[Unit]
Description=agent-bus wake daemon (wakes idle Claude Code, Codex and Copilot CLI sessions on wake=true messages)
After=network-online.target

[Service]
Type=simple
Environment=PATH=%h/.local/bin:/usr/local/bin:/usr/bin:/bin
ExecStart=${BIN_DIR}/agent-bus-wake
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
EOF
  systemctl --user daemon-reload
  systemctl --user enable --now agent-bus-wake.service
  echo "[agent-bus] Wake service enabled: systemctl --user status agent-bus-wake"
fi

# Verify connectivity
echo ""
echo "[agent-bus] Testing connection to ${URL} ..."
python3 - "$REPO_DIR" "$CONFIG_FILE" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
from agent_bus.client import AgentBusClient, AgentBusError

client = AgentBusClient(config_path=sys.argv[2])
try:
    h = client.health()
    agents = client.list_agents()
    print(f"[agent-bus] OK ({h}) — {len(agents)} registered agent(s).")
except AgentBusError as exc:
    print(f"[agent-bus] WARNING: server unreachable for now ({exc})")
    print("  Check that the service is running and that Tailscale/WireGuard is up.")
PY
