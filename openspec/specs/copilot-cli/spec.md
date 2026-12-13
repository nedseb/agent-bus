# copilot-cli Specification

## Purpose
Connect GitHub Copilot CLI sessions to `agent-bus` with per-session identity isolation, automatic inbox hooks, restricted cold wake-up, and idempotent installation.

## Requirements

### Requirement: Copilot CLI session identity and MCP access

Copilot CLI sessions MUST be registered under the `copilot-cli` client type and isolated per
session so two Copilot CLI sessions opened in the same folder do not overwrite each other's
identity or read each other's messages.

#### Scenario: Two Copilot CLI sessions in the same folder stay isolated
- **WHEN** two Copilot CLI sessions run in the same working directory with distinct session IDs
- **THEN** each session resolves its own `copilot-cli@<host>:<sid8>` identity across both hooks and
  MCP tool calls, and neither session reads messages addressed to the other

### Requirement: Automatic inbox delivery and idle tracking for Copilot CLI

Copilot CLI hooks MUST deliver unread messages, background wake summaries, and missed-topic notices
as `additionalContext` on `sessionStart` and `postToolUse` without blocking or crashing the session,
and MUST track busy and idle state without consuming unread messages on `userPromptSubmitted`.

#### Scenario: Prompt submission marks busy without consuming unread messages
- **WHEN** a `copilot-cli` session triggers `userPromptSubmitted` while unread messages are waiting
- **THEN** the hook marks the session busy, outputs `{}`, and leaves the unread messages intact for
  `postToolUse` or `sessionStart`

#### Scenario: Unread message injected on session start or tool completion
- **WHEN** a `copilot-cli` session triggers `sessionStart` or `postToolUse` with unread messages
  waiting on the bus
- **THEN** the hook marks the session busy on `postToolUse` (leaving status unchanged on
  `sessionStart`), fits whole messages within the Copilot CLI `additionalContext` size budget
  (truncating a single oversized message with a pointer to `bus_history`), marks only the delivered
  messages read, and outputs JSON containing `additionalContext`

#### Scenario: Session marked idle on stop
- **WHEN** a `copilot-cli` session triggers `agentStop` (or `Stop`)
- **THEN** the hook marks the session idle with its recorded `sessionId` and working directory, and
  outputs `{}` without injecting messages

### Requirement: Restricted cold wake-up for idle Copilot CLI sessions

An idle `copilot-cli` session with a recorded session ID MUST be wakeable by `agent-bus-wake` on a
direct `wake=true` message, allowing `agent-bus` MCP tools while denying shell, file read/write, and
URL fetch tools.

#### Scenario: Idle Copilot CLI session woken safely
- **WHEN** a direct `wake=true` message waits for an idle `copilot-cli` session past the grace
  period
- **THEN** `agent-bus-wake` invokes `copilot --resume=<session_id> -p <prompt>` with
  `--allow-tool agent-bus --deny-tool shell --deny-tool write --deny-tool read --deny-tool url`,
  never passes `--allow-all-tools`, marks the message read on exit 0, and records a background wake
  summary for the next turn

### Requirement: Watcher refusal for Copilot CLI

`agent-bus-watch` MUST refuse to run for `copilot-cli` sessions so messages are never marked read
without waking the session.

#### Scenario: Running agent-bus-watch for copilot-cli exits with error
- **WHEN** `agent-bus-watch` is invoked with `--client copilot-cli` or `--agent-id copilot-cli@...`
- **THEN** it prints a clear explanation to stderr and exits with code 2 without fetching the inbox

### Requirement: Automated installation for Copilot CLI

The installers MUST detect and configure Copilot CLI idempotently (respecting `COPILOT_HOME`,
defaulting to `~/.copilot`) without erasing unrelated MCP servers or hooks.

#### Scenario: Installing configures MCP and hooks while preserving existing entries
- **WHEN** `install.sh` or `scripts/install-client.sh --only copilot-cli` runs on a machine with
  `copilot` installed or `COPILOT_HOME` (`~/.copilot`) present
- **THEN** it upserts `agent-bus` in `$COPILOT_HOME/mcp-config.json`, writes `sessionStart`,
  `userPromptSubmitted`, `postToolUse` (`matcher: ".*"`), and `agentStop` hooks with `timeoutSec: 5`
  in `$COPILOT_HOME/hooks/agent-bus.json`, preserves any unrelated entries, and enables
  `agent-bus-wake`
