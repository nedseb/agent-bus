## MODIFIED Requirements

### Requirement: OpenCode client identity and MCP access

OpenCode sessions MUST be registered under the `opencode` client type, scoped per session across
plugin hooks and MCP tool calls, and MUST be included in `WAKEABLE_CLIENTS` so `agent-bus-wake`
can wake idle sessions with restricted permissions on direct `wake=true` messages.

#### Scenario: OpenCode session registers under its own client type
- **WHEN** `agent-bus-hook --client opencode` or `agent-bus-mcp --client opencode` runs
- **THEN** it resolves an identity prefixed with `opencode@<host>` (or `opencode@<host>:<sid8>`
  when `session_id` is provided) and is eligible for restricted wake-up via `agent-bus-wake`

### Requirement: Watcher refusal for OpenCode

`agent-bus-watch` MUST refuse to run for `opencode` sessions so messages are never marked read
without waking the session.

#### Scenario: Running agent-bus-watch for opencode exits with error
- **WHEN** `agent-bus-watch` is invoked with `--client opencode` or `--agent-id opencode@...`
- **THEN** it prints a clear explanation to stderr mentioning that hooks deliver messages during
  turns and `agent-bus-wake` wakes the session on `wake=true`, and exits with code 2 without
  fetching the inbox

### Requirement: JSONC-safe automated installation for OpenCode

The installers MUST detect OpenCode (including `~/.opencode/bin/opencode`), install the v2 plugin
to `$OPENCODE_CONFIG_DIR/plugins/agent-bus.js` and the hidden restricted wake agent to
`$OPENCODE_CONFIG_DIR/agents/agent-bus-wake.md`, upsert `agent-bus` under `"mcp"` in
`$OPENCODE_CONFIG_DIR/opencode.json` when it is strict JSON, leave JSONC files with comments
untouched with a printed snippet, and enable `agent-bus-wake.service` when OpenCode is detected.

#### Scenario: Installing configures MCP and plugin while preserving JSONC files
- **WHEN** `install.sh` or `scripts/install-client.sh --only opencode` runs
- **THEN** it writes `$OPENCODE_CONFIG_DIR/plugins/agent-bus.js` and
  `$OPENCODE_CONFIG_DIR/agents/agent-bus-wake.md`, upserts `mcp["agent-bus"]` in `opencode.json`
  (or leaves `opencode.json` untouched with a warning and JSON snippet if it contains JSONC
  comments), and `install.sh` enables `agent-bus-wake.service` when OpenCode is present

## ADDED Requirements

### Requirement: Restricted automatic wake-up for idle OpenCode sessions

When an idle `opencode` session with a recorded `session_id` has an unread direct message with
`wake=true`, `agent-bus-wake` MUST wake that session using a hidden, deny-by-default OpenCode agent
(`agent-bus-wake`) that exposes only the `agent-bus` MCP tools (excluding `bus_wait_for_message`)
and denies shell, file, web, and subagent tools.

#### Scenario: Idle OpenCode session is woken with restricted permissions
- **WHEN** a direct message with `wake=true` targets an idle `opencode` session on the local host
- **THEN** `agent-bus-wake` claims the message, runs
  `opencode run --session <session_id> --agent agent-bus-wake <prompt>`, and marks the message read
  once the command exits with status 0

#### Scenario: Missing wake agent fails closed
- **WHEN** `$OPENCODE_CONFIG_DIR/agents/agent-bus-wake.md` is missing or removed
- **THEN** `opencode run --session <session_id> --agent agent-bus-wake` exits non-zero without
  falling back to the default `build` agent, and `agent-bus-wake` releases the claim according to
  its normal failure handling

#### Scenario: Wake agent is hidden from interactive selection and blocks non-bus tools
- **WHEN** OpenCode loads `$OPENCODE_CONFIG_DIR/agents/agent-bus-wake.md`
- **THEN** the agent is marked `hidden: true`, exposes `agent-bus` MCP tools (except
  `bus_wait_for_message`), and denies shell, file read/write/edit, web, and subagent tools
