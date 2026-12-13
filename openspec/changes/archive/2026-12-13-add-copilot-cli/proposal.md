# Proposal: Add GitHub Copilot CLI support (`copilot-cli`)

**Issue:** https://github.com/nedseb/agent-bus/issues/23

## Why

Users running GitHub Copilot CLI alongside Claude Code, Codex, and Antigravity cannot yet connect
Copilot CLI sessions to `agent-bus`. Without native support, Copilot CLI sessions cannot discover
other agents, receive automatic inbox notifications during work, or be woken safely when idle.

## What Changes

Add `copilot-cli` as a first-class client type across `agent-bus`:

1. **Identity & session isolation**: recognize `copilot-cli` sessions (both MCP and hooks) using the
   common `copilot` ancestor process so multiple Copilot CLI sessions in the same folder keep
   distinct identities.
2. **Automatic inbox hooks & busy/idle tracking**: handle GitHub Copilot CLI hook events
   (`userPromptSubmitted`, `postToolUse`, `agentStop`, plus Claude-style equivalents) and return
   `additionalContext` for unread messages, wake summaries, and missed-topic notices.
3. **Restricted cold wake-up**: allow `agent-bus-wake` to resume an idle `copilot-cli` session on
   direct `wake=true` messages using `copilot --resume <session_id> -p <prompt>` restricted strictly
   to `agent-bus` MCP tools (`--allow-tool agent-bus --deny-tool shell --deny-tool write`), never
   `--allow-all-tools`.
4. **Watcher guard**: refuse `agent-bus-watch` for `copilot-cli` (exit 2) until background-task
   wake-up is proven, preventing unread messages from being silently consumed.
5. **Installer & documentation**: configure `~/.copilot/mcp-config.json` and
   `~/.copilot/hooks/agent-bus.json` in `scripts/install-client.sh --only copilot-cli`, auto-detect
   Copilot CLI in `install.sh`, and update `README.md`.

## Out of Scope

- **GitHub Copilot in VS Code** (`copilot-vscode`): handled in a separate PR because VS Code uses
  `~/.config/Code/User/mcp.json`, shares a single `code` process across tabs, and does not support
  external cold wake-up.
- **OpenCode**: handled in a separate PR.
