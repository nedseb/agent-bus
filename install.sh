#!/usr/bin/env bash
set -euo pipefail

# Install or update agent-bus from its latest release.
#
# Usage:
#   curl -fsSL https://raw.githubusercontent.com/nedseb/agent-bus/main/install.sh | bash
#   curl -fsSL https://raw.githubusercontent.com/nedseb/agent-bus/main/install.sh | bash -s -- --url <server-url>
#
# Options:
#   --url <url>                   Client only: use the server running on another machine
#   --bind <ip>, --port <port>    Address of the local server (default: 127.0.0.1:8765)
#
# Environment:
#   AGENT_BUS_DIR    Where to clone (default: ~/.local/share/agent-bus-src)
#   AGENT_BUS_TOKEN  Server token for --url (default: asked on the terminal)

REPO_URL="${AGENT_BUS_REPO:-https://github.com/nedseb/agent-bus.git}"
DIR="${AGENT_BUS_DIR:-$HOME/.local/share/agent-bus-src}"
CFG_DIR="$HOME/.config/agent-bus"
UNIT_DIR="$HOME/.config/systemd/user"

say() { echo "[agent-bus] $*"; }
die() {
  echo "[agent-bus] Error: $*" >&2
  exit 1
}

check_requirements() {
  [[ "$(uname -s)" == Linux ]] || die "only Linux is supported."
  local cmd
  for cmd in git python3 systemctl; do
    command -v "$cmd" >/dev/null || die "$cmd is required."
  done
  python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || die "Python 3.11 or later is required."
}

fetch_latest_release() {
  local installed tag
  installed="$(readlink -f "$HOME/.local/bin/agent-bus-mcp" 2>/dev/null || true)"
  if [[ -n "$installed" && "$installed" != "$(readlink -m "$DIR")/bin/agent-bus-mcp" ]]; then
    die "agent-bus is already installed from ${installed%/bin/*}. Update that clone with git, or set AGENT_BUS_DIR."
  fi

  tag="$(git ls-remote --tags --refs --sort=-v:refname "$REPO_URL" 'v*' | sed -n '1s|.*refs/tags/||p')"
  [[ -n "$tag" ]] || die "no release found in $REPO_URL."

  if [[ -e "$DIR" ]]; then
    [[ -d "$DIR/.git" ]] || die "$DIR exists and is not an agent-bus clone."
    # Releases are checked out detached: a branch means that somebody works in this clone.
    if git -C "$DIR" symbolic-ref --quiet HEAD >/dev/null || [[ -n "$(git -C "$DIR" status --porcelain)" ]]; then
      die "$DIR is on a branch or has local changes. Update it with git."
    fi
    git -C "$DIR" fetch --quiet --tags origin
    git -C "$DIR" checkout --quiet --detach "$tag"
  else
    git -c advice.detachedHead=false clone --quiet --branch "$tag" "$REPO_URL" "$DIR"
  fi
  say "Using $tag in $DIR"
}

store_token() {
  local token="${AGENT_BUS_TOKEN:-}"
  if [[ -z "$token" ]]; then
    [[ -f "$CFG_DIR/token" ]] && return
    # stdin is the script itself when it is piped into bash: ask on the terminal.
    { read -rsp "Token (from ~/.config/agent-bus/token on the server): " token </dev/tty && echo >/dev/tty; } 2>/dev/tty ||
      die "no terminal to ask for the token: set AGENT_BUS_TOKEN."
    [[ -n "$token" ]] || die "empty token."
  fi
  mkdir -p "$CFG_DIR"
  chmod 700 "$CFG_DIR"
  (umask 077 && printf '%s\n' "$token" >"$CFG_DIR/token")
}

has_copilot_cli() {
  local bin resolved
  bin="$(command -v copilot 2>/dev/null || true)"
  [[ -n "$bin" ]] || return 1
  resolved="$(readlink -f "$bin" 2>/dev/null || printf '%s' "$bin")"
  # VS Code packages install a copilot-shim symlink at /usr/bin/copilot: not a standalone CLI.
  [[ "$resolved" != *"copilot-shim"* ]]
}

configure_clients() {
  local client has_wake=0 wake=() found=()
  if command -v claude >/dev/null || [[ -d "$HOME/.claude" ]]; then found+=(claude); fi
  if command -v codex >/dev/null || [[ -d "$HOME/.codex" ]]; then found+=(codex); fi
  if has_copilot_cli; then
    found+=(copilot-cli)
  elif command -v code >/dev/null || [[ -d "${VSCODE_USER_DIR:-$HOME/.config/Code/User}" ]]; then
    found+=(copilot-vscode)
  fi
  if command -v opencode >/dev/null || [[ -x "$HOME/.opencode/bin/opencode" ]]; then found+=(opencode); fi
  if command -v agy >/dev/null || compgen -G "$HOME/.gemini/antigravity*" >/dev/null; then found+=(antigravity); fi
  ((${#found[@]})) || die "no supported agent found (Claude Code, Codex, Copilot CLI, Copilot VS Code, OpenCode or Antigravity)."

  for client in "${found[@]}"; do
    # The wake service handles Claude Code, Codex and Copilot CLI (not Antigravity, Copilot VS Code or OpenCode).
    wake=()
    if [[ "$client" != antigravity && "$client" != copilot-vscode && "$client" != opencode ]]; then
      wake=(--with-wake)
      has_wake=1
    fi
    "$DIR/scripts/install-client.sh" --only "$client" "${wake[@]}" "$@"
  done
  if ((has_wake)); then
    systemctl --user restart agent-bus-wake.service
  fi
  say "Configured: ${found[*]}"
  say "Restart your agent sessions to load agent-bus."
  if [[ " ${found[*]} " == *" codex "* ]]; then
    say "Codex: open /hooks and trust the three agent-bus hooks."
  fi
}

restart_server() {
  systemctl --user restart agent-bus.service
  sleep 1 # let it listen before the clients test the connection
}

main() {
  local url="" bind="" port=""
  while (($#)); do
    case "$1" in
      --url) url="${2:?--url needs a value}" ;;
      --bind) bind="${2:?--bind needs a value}" ;;
      --port) port="${2:?--port needs a value}" ;;
      *) die "unknown option: $1" ;;
    esac
    shift 2
  done
  if [[ -n "$url" && -n "$bind$port" ]]; then
    die "--url is for a client-only machine: do not combine it with --bind or --port."
  fi

  check_requirements
  fetch_latest_release

  if [[ -n "$url" ]]; then
    store_token
    configure_clients --url "$url"
  elif [[ -z "$bind$port" && -f "$CFG_DIR/config.json" ]]; then
    # Update: keep the current addresses.
    if [[ -f "$UNIT_DIR/agent-bus.service" ]]; then restart_server; fi
    configure_clients
  else
    bind="${bind:-127.0.0.1}"
    port="${port:-8765}"
    "$DIR/scripts/install-server.sh" --bind "$bind" --port "$port" >/dev/null
    restart_server
    configure_clients --url "http://$bind:$port"
  fi
}

# Keep this call last: a partly downloaded script then does nothing.
main "$@"
