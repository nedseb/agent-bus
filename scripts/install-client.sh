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

# Run agent_bus/client_config.py of this clone, whatever the current directory is
edit_config() {
  python3 -c 'import sys; sys.path.insert(0, sys.argv.pop(1)); from agent_bus.client_config import main; main()' "$REPO_DIR" "$@"
}

mkdir -p "$BIN_DIR" "$CFG_DIR"
chmod 700 "$CFG_DIR"

for cmd in agent-bus-server agent-bus-mcp agent-bus-hook agent-bus-call-hook agent-bus-watch agent-bus-wake agent-bus-status agent-bus-open agent-bus-vscode-wake; do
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

edit_config bus "$CONFIG_FILE" "$URL" "$TOKEN_FILE"

# 1. Configure Antigravity (~/.gemini/config/mcp_config.json + hooks.json)
if [[ -z "$ONLY" || "$ONLY" == "antigravity" ]]; then
  edit_config antigravity "$HOME/.gemini/config" "$BIN_DIR"
  # Install /bus-watch skill for Antigravity
  mkdir -p "$HOME/.gemini/config/skills/bus-watch"
  cp "$REPO_DIR/config/bus-watch.md" "$HOME/.gemini/config/skills/bus-watch/SKILL.md"
  echo "[agent-bus] Antigravity skill installed: $HOME/.gemini/config/skills/bus-watch/SKILL.md"
fi

# 2. Configure Claude Code (~/.claude.json + ~/.claude/settings.json)
if [[ -z "$ONLY" || "$ONLY" == "claude" ]]; then
  edit_config claude "$HOME" "$BIN_DIR"
  # Install /bus-watch slash command for Claude Code
  mkdir -p "$HOME/.claude/commands"
  cp "$REPO_DIR/config/bus-watch.md" "$HOME/.claude/commands/bus-watch.md"
  echo "[agent-bus] Claude Code command installed: $HOME/.claude/commands/bus-watch.md"
fi

# 3. Configure Codex (~/.codex/config.toml + ~/.codex/hooks.json + skill)
if [[ -z "$ONLY" || "$ONLY" == "codex" ]]; then
  edit_config codex "$HOME/.codex" "$BIN_DIR"
  mkdir -p "$HOME/.codex/skills/bus-watch"
  cp "$REPO_DIR/config/bus-watch.md" "$HOME/.codex/skills/bus-watch/SKILL.md"
  echo "[agent-bus] Codex skill installed: $HOME/.codex/skills/bus-watch/SKILL.md"
fi

# 4. Configure GitHub Copilot (CLI and VS Code 1.150+ unified runtime: $COPILOT_HOME/mcp-config.json + $COPILOT_HOME/hooks/agent-bus.json)
# Both runtimes share these files; agent-bus-mcp and agent-bus-hook automatically switch from
# `copilot-cli` to `copilot-vscode` when spawned under VS Code's `copilot-runtime`.
if [[ -z "$ONLY" || "$ONLY" == "copilot-cli" || "$ONLY" == "copilot-vscode" ]]; then
  edit_config copilot "${COPILOT_HOME:-$HOME/.copilot}" "$BIN_DIR"
  if [[ "$ONLY" == "copilot-vscode" ]] || command -v code >/dev/null; then
    "$REPO_DIR/scripts/install-vscode-extension.sh"
  fi
fi

# 5. Configure OpenCode ($OPENCODE_CONFIG_DIR/opencode.json + plugins/agent-bus.js)
if [[ -z "$ONLY" || "$ONLY" == "opencode" ]]; then
  OPENCODE_DIR="${OPENCODE_CONFIG_DIR:-${XDG_CONFIG_HOME:-$HOME/.config}/opencode}"
  mkdir -p "$OPENCODE_DIR/plugins"
  cp "$REPO_DIR/config/opencode-plugin.js" "$OPENCODE_DIR/plugins/agent-bus.js"
  edit_config opencode "$OPENCODE_DIR" "$BIN_DIR"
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
