# Design: OpenCode (`opencode`)

## Key Decisions

1. **Zero-dependency OpenCode v2 ESM plugin (`config/opencode-plugin.js`)**
   - OpenCode v2.5+ requires plugins to export a default object `{ id, setup(ctx) }`.
   - Uses `node:child_process` `execFileSync` (no shell, 5 s timeout, silent on offline bus) to call
     `agent-bus-hook --client opencode`.
   - `ctx.tool.hook("execute.after")`: appends unread bus messages to `event.result.content` on
     completed tool calls so the notice is persisted in the session's tool result history.
   - `ctx.event.subscribe`: subscribes to `session.execution.started` (marks busy and injects any
     unread notice via `ctx.session.synthetic`) and `session.execution.succeeded` / `failed` /
     `interrupted` (marks idle via `Stop`).

2. **No unrestricted cold wake-up**
   - OpenCode's default `build` agent allows all actions (`*`). Keeping `opencode` out of
     `WAKEABLE_CLIENTS` prevents a bus message from executing shell commands or editing files
     without user approval. Restricted OpenCode wake-up can be added in a dedicated follow-up.

3. **JSONC safety for `opencode.json`**
   - If `opencode.json` contains JSONC comments and fails strict `json.loads`, `install-client.sh`
     leaves it untouched and prints the exact `"mcp"` snippet to paste manually.
