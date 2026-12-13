# opencode Specification

## Purpose
Connect OpenCode (v2.5+) sessions to `agent-bus` with MCP access, automatic inbox delivery and
idle tracking via a native OpenCode v2 plugin, watcher refusal, web UI support, and JSONC-safe
idempotent installation.

## Requirements

### Requirement: OpenCode client identity and MCP access

OpenCode sessions MUST be registered under the `opencode` client type, scoped per session across
plugin hooks and MCP tool calls, and MUST NOT be included in `WAKEABLE_CLIENTS` until restricted
wake permissions are supported.

#### Scenario: OpenCode session registers under its own client type
- **WHEN** `agent-bus-hook --client opencode` or `agent-bus-mcp --client opencode` runs
- **THEN** it resolves an identity prefixed with `opencode@<host>` (or `opencode@<host>:<sid8>`
  when `session_id` is provided) and is never targeted by `agent-bus-wake`

### Requirement: Automatic inbox delivery and idle tracking via OpenCode v2 plugin

The installed OpenCode v2 plugin (`export default { id: "agent-bus", setup(ctx) }`) MUST invoke
`agent-bus-hook --client opencode` without blocking or crashing OpenCode when the bus is
unreachable, injecting unread messages into completed tool results via `tool.hook("execute.after")`
and tracking busy/idle state via `session.execution.*` events.

#### Scenario: Unread message injected on tool completion
- **WHEN** an `opencode` session completes a tool call (`tool.hook("execute.after")`) while unread
  messages are waiting on the bus
- **THEN** the plugin invokes `agent-bus-hook --client opencode` (`PostToolUse`), marks the session
  busy and delivered messages read, and appends the notice to the tool result content

#### Scenario: Session marked busy on execution start and idle on execution end
- **WHEN** an `opencode` session emits `session.execution.started`
- **THEN** the plugin invokes `agent-bus-hook --client opencode` (`UserPromptSubmit`), marks the
  session busy, and injects any unread notice as a synthetic message
- **WHEN** an `opencode` session emits `session.execution.succeeded`, `session.execution.failed`,
  or `session.execution.interrupted`
- **THEN** the plugin invokes `agent-bus-hook --client opencode` (`Stop`), marking the session idle
  without consuming unread messages

### Requirement: Watcher refusal for OpenCode

`agent-bus-watch` MUST refuse to run for `opencode` sessions so messages are never marked read
without waking the session.

#### Scenario: Running agent-bus-watch for opencode exits with error
- **WHEN** `agent-bus-watch` is invoked with `--client opencode` or `--agent-id opencode@...`
- **THEN** it prints a clear explanation to stderr (without claiming `agent-bus-wake` wakes it) and
  exits with code 2 without fetching the inbox

### Requirement: JSONC-safe automated installation for OpenCode

The installers MUST detect OpenCode (including `~/.opencode/bin/opencode`), install the v2 plugin
to `$OPENCODE_CONFIG_DIR/plugins/agent-bus.js`, upsert `agent-bus` under `"mcp"` in
`$OPENCODE_CONFIG_DIR/opencode.json` when it is strict JSON, leave JSONC files with comments
untouched with a printed snippet, and NOT enable `agent-bus-wake` for OpenCode alone.

#### Scenario: Installing configures MCP and plugin while preserving JSONC files
- **WHEN** `install.sh` or `scripts/install-client.sh --only opencode` runs
- **THEN** it writes `$OPENCODE_CONFIG_DIR/plugins/agent-bus.js`, upserts `mcp["agent-bus"]` in
  `opencode.json` (or leaves `opencode.json` untouched with a warning and JSON snippet if it
  contains JSONC comments), and `install.sh` does not enable `agent-bus-wake.service` for OpenCode
  alone

### Requirement: Web page displays OpenCode distinctly

The web page MUST display `opencode` sessions under the readable label `OpenCode`.

#### Scenario: OpenCode session appears in the feed and session list
- **WHEN** an `opencode` session is present in `/web/state`
- **THEN** the web page labels it `OpenCode` rather than raw `opencode`
