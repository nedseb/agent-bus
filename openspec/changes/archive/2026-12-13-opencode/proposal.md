# Proposal: OpenCode support (`opencode`)

Issue: https://github.com/nedseb/agent-bus/issues/40

## Why

Developers running **OpenCode** (v2.5+) alongside Claude Code, Codex, Copilot, and Antigravity need
OpenCode sessions to participate in `agent-bus` with MCP tools, automatic inbox delivery during
turns, and busy/idle tracking.

## What Changes

- Register `opencode` as a supported client across `agent-bus-mcp`, `agent-bus-hook`, ancestor
  scope detection (`opencode`), and the web UI (`OpenCode`), keeping it out of `WAKEABLE_CLIENTS`.
- Ship a zero-dependency OpenCode v2 ESM plugin (`config/opencode-plugin.js`, installed to
  `$OPENCODE_CONFIG_DIR/plugins/agent-bus.js`) exporting `{ id: "agent-bus", setup(ctx) }`, using
  `ctx.tool.hook("execute.after")` and `ctx.event.subscribe` (`session.execution.started`,
  `session.execution.succeeded`, `session.execution.failed`, `session.execution.interrupted`).
- Refuse `agent-bus-watch` for `opencode` (exit code 2, without claiming `agent-bus-wake` wakes
  it).
- Extend `scripts/install-client.sh` (`--only opencode`) and `install.sh` (detecting `opencode` in
  `PATH` or `~/.opencode/bin/opencode`, without enabling `agent-bus-wake` for OpenCode alone) to
  configure `$OPENCODE_CONFIG_DIR/opencode.json` (leaving JSONC files with comments untouched) and
  install the plugin.
- Document OpenCode v2 support and limits in `README.md`.

## Out of Scope

- Cold wake-up (`agent-bus-wake`) for OpenCode: OpenCode's default `build` agent allows all tools
  without restriction (`effect: "allow"` on `*`), so cold wake-up requires dedicated restricted
  permissions (tracked separately).
