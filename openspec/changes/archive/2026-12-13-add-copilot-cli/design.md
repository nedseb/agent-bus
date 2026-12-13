# Design: GitHub Copilot CLI (`copilot-cli`)

## Overview

`copilot-cli` follows the same architecture as `claude` and `codex`, using only the Python standard
library at runtime.

## Components

1. **`agent_bus/config.py`**:
   - In `detect_ancestor_scope()`, map `"copilot-cli"` to `targets = ("copilot",)` so each Copilot
     CLI process has its own `pid_<pid>_<starttime>` identity scope.

2. **`agent_bus/hook.py`**:
   - Accept `"copilot-cli"` in `--client`.
   - Read session ID from `payload.get("session_id") or payload.get("sessionId") or payload.get("conversationId")`.
   - Normalize Copilot native event names:
     - `agentStop` / `Stop` -> mark session `idle` and return `{}`.
     - `userPromptSubmitted` / `postToolUse` (as well as `UserPromptSubmit` / `PostToolUse`) -> mark
       session `busy` and fetch inbox + wake notes + missed counts.
   - Output format for `copilot-cli`:
     - When triggered by Copilot's native camelCase events (`userPromptSubmitted`, `postToolUse`),
       return `{"additionalContext": notice}` as documented by `copilot help hooks`.
     - When triggered by Claude-style PascalCase events (`UserPromptSubmit`, `PostToolUse`), keep
       `{"hookSpecificOutput": {"hookEventName": event_name, "additionalContext": notice}}`.

3. **`agent_bus/topics.py` & `agent_bus/wake_daemon.py`**:
   - Add `"copilot-cli"` to `WAKEABLE_CLIENTS` in `agent_bus/topics.py`.
   - Resolve `copilot` binary via `_resolve_bin("copilot", copilot_bin)` in `WakeDaemon`.
   - Build wake command for `copilot-cli`:
     ```python
     [
         self.copilot_bin,
         "--resume",
         session_id,
         "-p",
         prompt,
         "--allow-tool",
         "agent-bus",
         "--deny-tool",
         "shell",
         "--deny-tool",
         "write",
     ]
     ```
   - `build_wake_prompt()` describes the background turn accurately for `copilot-cli`
     (`copilot --resume -p`).
   - Like `claude`, `copilot-cli` marks messages read on exit 0 and records a `wake_note` for the
     next interactive turn.

4. **`agent_bus/watch.py`**:
   - Generalize the refusal check from `inferred_client == "codex"` to
     `inferred_client in ("codex", "copilot-cli")` with a clear message and exit code 2.

5. **`agent_bus/mcp_server.py`**:
   - Update tool descriptions mentioning supported clients to include Copilot CLI.

6. **`scripts/install-client.sh` & `install.sh`**:
   - `scripts/install-client.sh`: support `--only copilot-cli` (and include it when `--only` is
     omitted). Upsert `mcpServers.agent-bus` in `~/.copilot/mcp-config.json` (preserving existing
     servers) and write `~/.copilot/hooks/agent-bus.json` (`version: 1`, `userPromptSubmitted`,
     `postToolUse` with `matcher: ".*"`, `agentStop`, `timeoutSec: 5`, `bash: "... --client copilot-cli"`).
   - `install.sh`: auto-detect `copilot-cli` when `command -v copilot` or `[[ -d "$HOME/.copilot" ]]`,
     and enable `--with-wake` for it.

7. **`README.md`**:
   - Add Copilot CLI to the supported agents list, delivery matrix, and installation notes.
