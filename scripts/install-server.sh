#!/usr/bin/env bash
set -euo pipefail

# Install the central agent-bus HTTP server as a systemd --user service.
# Usage:
#   ./scripts/install-server.sh [--bind 127.0.0.1] [--port 8765]
#
# - With Tailscale: keep default --bind 127.0.0.1 and expose privately via `tailscale serve`.
# - With WireGuard: pass your WireGuard interface IP (e.g. --bind 10.0.0.1).

BIND="127.0.0.1"
PORT="8765"

while [[ $# -gt 0 ]]; do
  case "$1" in
    --bind) BIND="$2"; shift 2 ;;
    --port) PORT="$2"; shift 2 ;;
    -h|--help)
      sed -n '3,10p' "$0"
      exit 0
      ;;
    *) echo "Unknown option: $1" >&2; exit 1 ;;
  esac
done

REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"
BIN_DIR="$HOME/.local/bin"
CFG_DIR="$HOME/.config/agent-bus"
DATA_DIR="$HOME/.local/share/agent-bus"
SYSTEMD_DIR="$HOME/.config/systemd/user"
TOKEN_FILE="$CFG_DIR/token"
CONFIG_FILE="$CFG_DIR/config.json"

mkdir -p "$BIN_DIR" "$CFG_DIR" "$DATA_DIR" "$SYSTEMD_DIR"
chmod 700 "$CFG_DIR"

# Symlink executables
for cmd in agent-bus-server agent-bus-mcp agent-bus-hook agent-bus-call-hook agent-bus-watch agent-bus-wake agent-bus-status agent-bus-open; do
  chmod +x "$REPO_DIR/bin/$cmd"
  ln -sfn "$REPO_DIR/bin/$cmd" "$BIN_DIR/$cmd"
done

# Generate 256-bit Bearer token if missing
if [[ ! -f "$TOKEN_FILE" ]]; then
  python3 -c "import secrets; print(secrets.token_urlsafe(32))" > "$TOKEN_FILE"
  chmod 600 "$TOKEN_FILE"
  echo "[agent-bus] Token generated in $TOKEN_FILE (chmod 600)"
else
  chmod 600 "$TOKEN_FILE"
  echo "[agent-bus] Keeping existing token: $TOKEN_FILE"
fi

# Create default local config.json if missing
if [[ ! -f "$CONFIG_FILE" ]]; then
  cat > "$CONFIG_FILE" <<EOF
{
  "url": "http://${BIND}:${PORT}",
  "token_file": "${TOKEN_FILE}",
  "db_path": "${DATA_DIR}/bus.db",
  "timeout": 3.0
}
EOF
  chmod 600 "$CONFIG_FILE"
  echo "[agent-bus] Config written to $CONFIG_FILE"
fi

# Install systemd --user unit
cat > "$SYSTEMD_DIR/agent-bus.service" <<EOF
[Unit]
Description=agent-bus central messaging server (Antigravity, Claude Code, Codex and Copilot CLI)
After=network-online.target

[Service]
Type=simple
ExecStart=${BIN_DIR}/agent-bus-server --host ${BIND} --port ${PORT}
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target
EOF

systemctl --user daemon-reload
systemctl --user enable --now agent-bus.service

echo ""
echo "[agent-bus] Server running at http://${BIND}:${PORT}"
echo "  Status: systemctl --user status agent-bus"
echo "  Logs:   journalctl --user -u agent-bus -f"
echo ""
if [[ "$BIND" == "127.0.0.1" ]]; then
  echo "To expose it over private HTTPS on your Tailscale tailnet:"
  echo "  tailscale serve --bg --https=${PORT} http://127.0.0.1:${PORT}"
  echo ""
fi
echo "To configure the clients (Antigravity, Claude Code, Codex) on THIS machine:"
echo "  $REPO_DIR/scripts/install-client.sh --url http://${BIND}:${PORT}"
echo ""
echo "For ANOTHER machine (Tailscale / WireGuard), copy the token from $TOKEN_FILE, then run:"
echo "  ./scripts/install-client.sh --url https://<machine>.<tailnet>.ts.net:${PORT} --token \"<TOKEN>\""
