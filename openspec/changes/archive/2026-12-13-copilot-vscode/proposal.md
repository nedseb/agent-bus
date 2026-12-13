# Proposal: GitHub Copilot in VS Code support (`copilot-vscode`)

Issue: https://github.com/nedseb/agent-bus/issues/37

## Why

VS Code 1.150+ runs GitHub Copilot through a unified `copilot-runtime` process that loads the same
`~/.copilot/mcp-config.json` and `~/.copilot/hooks/agent-bus.json` files as Copilot CLI. Without
distinct detection, VS Code chats register as `copilot-cli` and are mistakenly treated as wakeable
by `agent-bus-wake`.

## What Changes

- Automatically switch `agent-bus-mcp` and `agent-bus-hook` from `copilot-cli` to `copilot-vscode`
  when `copilot-runtime` appears in the `/proc` ancestor chain (`is_launched_by_vscode()` /
  `resolve_copilot_client()`), while keeping standalone Copilot CLI (`MainThread`) as `copilot-cli`.
- Key `copilot-vscode` ancestor scope on `copilot-runtime` and keep `copilot-vscode` out of
  `WAKEABLE_CLIENTS`.
- Refuse `agent-bus-watch` for `copilot-vscode` (exit code 2, without claiming `agent-bus-wake`
  wakes it).
- Update `scripts/install-client.sh` (`--only copilot-vscode`) and `install.sh` (detecting VS Code
  without mistaking VS Code's `copilot-shim` or `~/.copilot` for a standalone CLI) to configure the
  unified `$COPILOT_HOME` without enabling `agent-bus-wake` for VS Code alone.
- Display `Copilot (VS Code)` distinctly in the web UI and document it (including shared MCP
  process limits) in `README.md`.

## Out of Scope

- Cold wake-up (`agent-bus-wake`) for VS Code Copilot sessions.
- Multi-tab chat isolation on MCP (all VS Code chats share one `copilot-runtime` MCP server).
- OpenCode integration (tracked separately).
