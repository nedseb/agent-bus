# copilot-vscode Specification

## Purpose
Connect GitHub Copilot inside Visual Studio Code (1.150+ unified Copilot runtime) to `agent-bus` as
a distinct `copilot-vscode` client sharing `~/.copilot/` configuration with `copilot-cli`, without
cold wake-up or watcher misuse.

## Requirements

### Requirement: Automatic Copilot VS Code client detection and MCP access

Processes spawned under VS Code's `copilot-runtime` MUST automatically register under the
`copilot-vscode` client type, distinct from `copilot-cli`, and MUST NOT be included in
`WAKEABLE_CLIENTS`.

#### Scenario: Copilot MCP and hooks switch from copilot-cli to copilot-vscode under copilot-runtime
- **WHEN** `agent-bus-mcp --client copilot-cli` or `agent-bus-hook --client copilot-cli` runs with
  `copilot-runtime` in its `/proc` ancestor chain
- **THEN** it resolves the client type as `copilot-vscode`, keys its ancestor scope on
  `copilot-runtime`, registers under `copilot-vscode@<host>` (or `copilot-vscode@<host>:<sid8>`),
  and is never targeted by `agent-bus-wake`

#### Scenario: Standalone Copilot CLI keeps the copilot-cli client type
- **WHEN** `agent-bus-mcp --client copilot-cli` or `agent-bus-hook --client copilot-cli` runs under
  standalone Copilot CLI (`MainThread`, even when launched inside a VS Code terminal or Claude Code)
- **THEN** it stays `copilot-cli` and remains wakeable

### Requirement: Automatic inbox delivery and idle tracking for Copilot VS Code

Copilot VS Code hooks MUST share `~/.copilot/hooks/agent-bus.json` with Copilot CLI, deliver unread
messages and missed-topic notices as `additionalContext` within the Copilot size budget on
`sessionStart` and `postToolUse`, mark busy on `userPromptSubmitted` without consuming unread
messages, and mark idle on `agentStop` (or `Stop`).

#### Scenario: Unread message injected on postToolUse and idle tracked on agentStop
- **WHEN** a `copilot-vscode` session triggers `userPromptSubmitted`, `postToolUse`, and `agentStop`
- **THEN** `userPromptSubmitted` marks busy without reading messages, `postToolUse` delivers unread
  messages via `additionalContext` within the 8 KiB budget and marks only delivered messages read,
  and `agentStop` marks the session idle without consuming messages

### Requirement: Watcher refusal for Copilot VS Code

`agent-bus-watch` MUST refuse to run for `copilot-vscode` sessions so messages are never marked
read without waking the chat.

#### Scenario: Running agent-bus-watch for copilot-vscode exits with error
- **WHEN** `agent-bus-watch` is invoked with `--client copilot-vscode` or
  `--agent-id copilot-vscode@...`
- **THEN** it prints a clear explanation to stderr (without claiming `agent-bus-wake` wakes it) and
  exits with code 2 without fetching the inbox

### Requirement: Unified installation for Copilot VS Code

The installers MUST configure the unified `$COPILOT_HOME` (`~/.copilot/mcp-config.json` and
`~/.copilot/hooks/agent-bus.json`) when VS Code is detected, without writing deprecated VS Code
`mcp.json` or `chat.hookFilesLocations` files and without enabling `agent-bus-wake` for VS Code
alone.

#### Scenario: Installing on a VS Code machine configures ~/.copilot without agent-bus-wake
- **WHEN** `install.sh` runs on a machine with VS Code (`VSCODE_USER_DIR` or `code`) and without
  standalone `copilot` CLI, or `scripts/install-client.sh --only copilot-vscode` runs
- **THEN** it writes `$COPILOT_HOME/mcp-config.json` and `$COPILOT_HOME/hooks/agent-bus.json`,
  leaves `$VSCODE_USER_DIR` untouched, and does not enable `agent-bus-wake` for `copilot-vscode`
  alone

### Requirement: Web page displays Copilot VS Code distinctly

The web page MUST display `copilot-vscode` sessions under a readable label distinct from
`copilot-cli`.

#### Scenario: Copilot VS Code session appears in the feed and session list
- **WHEN** a `copilot-vscode` session is present in `/web/state`
- **THEN** the web page labels it `Copilot (VS Code)` rather than raw `copilot-vscode`
