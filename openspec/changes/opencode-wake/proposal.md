## Why

Answers https://github.com/nedseb/agent-bus/issues/47.

OpenCode v2.5+ sessions can currently send and receive `agent-bus` messages only while a turn is
active, because `opencode` was intentionally left out of `WAKEABLE_CLIENTS` in v1.6.0: OpenCode's
default `build` agent grants wildcard tool permissions (`*`), which would be unsafe for an automatic
wake-up triggered by another agent.

OpenCode v2.5+ supports hidden custom primary agents defined as standalone Markdown files in
`$OPENCODE_CONFIG_DIR/agents/<name>.md` with explicit deny-by-default permission rules, and fails
closed (`Error: Agent not found`, exit code 1) when a requested `--agent` is missing. This enables
safe, restricted automatic wake-up for idle OpenCode sessions on `wake=true` messages.

## What Changes

- Ship a hidden restricted OpenCode agent template (`config/opencode-agent-wake.md`) installed to
  `$OPENCODE_CONFIG_DIR/agents/agent-bus-wake.md` (`mode: primary`, `hidden: true`, `"*": deny`,
  `"agent-bus_*": allow`, `"agent-bus_bus_wait_for_message": deny`), without modifying
  `opencode.json` (JSONC-safe).
- Add `opencode` to `WAKEABLE_CLIENTS` and teach `agent-bus-wake` to wake idle OpenCode sessions via
  `opencode run --session <session_id> --agent agent-bus-wake <prompt>`, resolving
  `~/.opencode/bin/opencode` in addition to `PATH` and standard bin directories.
- Update `scripts/install-client.sh` to install `agents/agent-bus-wake.md` (and run a best-effort
  `opencode reload` when the OpenCode service is running) and `install.sh` to enable
  `agent-bus-wake.service` when OpenCode is detected.
- Update `agent-bus-watch` refusal text for `opencode` so it explains that `agent-bus-wake` handles
  `wake=true` messages (matching Codex and Copilot CLI).
- Update `README.md` and tests (unit, installer, and real OpenCode v2.5+ end-to-end verification).

## Out of Scope

- Changing OpenCode's default interactive `build` agent permissions.
- Modifying `opencode.json` to register the wake agent (kept in a separate `agents/*.md` file so
  JSONC configs remain untouched).
- Waking multiple sessions at once or bypassing user approval rules.
- Supporting OpenCode v1.x HTTP routes (`/session/:id/message`).

## Capabilities

### Modified Capabilities
- `opencode`: add restricted automatic wake-up via `agent-bus-wake` and hidden `agent-bus-wake`
  agent file; update installer and watcher refusal requirements accordingly.

## Impact

- `config/opencode-agent-wake.md` (new template)
- `agent_bus/topics.py` (`WAKEABLE_CLIENTS`)
- `agent_bus/wake_daemon.py` (`opencode` binary resolution, command builder, wake prompt context)
- `agent_bus/watch.py` (refusal message for `opencode`)
- `scripts/install-client.sh` and `install.sh`
- `README.md`, `tests/test_agent_bus.py`, `tests/test_install.py`
