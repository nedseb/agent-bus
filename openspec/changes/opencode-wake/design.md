## Context

In `agent-bus` v1.6.0, OpenCode v2.5+ sessions gained MCP access and a native v2 plugin
(`plugins/agent-bus.js`) for inbox delivery during turns and `busy`/`idle` tracking, but automatic
wake-up (`agent-bus-wake`) was deferred because OpenCode's default `build` agent grants wildcard
permissions (`*`).

Verified against `opencode v2.5.1`:
- Standalone Markdown agent files in `$OPENCODE_CONFIG_DIR/agents/<id>.md` are loaded
  automatically without editing `opencode.json`.
- Frontmatter supports `mode: primary`, `hidden: true`, and ordered `permission` rules where
  `"*": deny` overrides default allow rules, followed by `"agent-bus_*": allow` and
  `"agent-bus_bus_wait_for_message": deny`.
- With those permissions, OpenCode exposes only the 8 `agent-bus` MCP tools to the model and
  excludes shell, read, edit, write, web, and subagent tools.
- Passing `--agent <unknown>` to `opencode run` fails closed (`Error: Agent not found`, exit 1)
  instead of falling back to `build`.
- Without `--standalone`, `opencode run --session <sid> --agent agent-bus-wake <prompt>` talks to
  the shared OpenCode background service, so an open TUI on that session sees the woken turn in
  place, and a closed session can still be resumed.

## Goals / Non-Goals

**Goals:**
- Wake idle OpenCode sessions on direct `wake=true` messages using the existing `agent-bus-wake`
  claim/retry/release lifecycle.
- Enforce least privilege: only `agent-bus` MCP tools (excluding `bus_wait_for_message`) are
  permitted during an automatic wake-up.
- Keep `opencode.json` untouched for the wake agent so JSONC configurations remain unaffected.
- Resolve `~/.opencode/bin/opencode` inside `agent-bus-wake` even when `systemd --user` does not
  include `~/.opencode/bin` in `PATH`.

**Non-Goals:**
- Changing permissions of the user's interactive `build` agent.
- Supporting OpenCode v1.x.

## Decisions

1. **Dedicated hidden Markdown agent (`config/opencode-agent-wake.md`)**:
   Installed to `$OPENCODE_CONFIG_DIR/agents/agent-bus-wake.md`. Using a separate Markdown file
   avoids rewriting `opencode.json` (which may contain JSONC comments) and keeps `agent-bus-wake`
   hidden (`hidden: true`) from interactive agent cycling (`shift+tab`).
2. **Deny `bus_wait_for_message` in the wake agent**:
   Matches `DEFAULT_ALLOWED_TOOLS` used for Claude Code, preventing a woken turn from blocking on
   another wait call until `wake_timeout`.
3. **Use `opencode run --session <sid> --agent agent-bus-wake <prompt>`**:
   Uses the official v2 CLI against the background service (no brittle internal HTTP routes),
   preserves the session's conversation history, and fails closed if `agent-bus-wake.md` is
   missing.
4. **Best-effort `opencode reload` on install**:
   After writing `agents/agent-bus-wake.md`, `scripts/install-client.sh` invokes `opencode reload`
   (ignoring failure if no OpenCode service is running) so an already-running OpenCode service
   picks up the new agent immediately.
5. **No double delivery during wake-up**:
   `WakeDaemon` claims the urgent messages before running `opencode run`, so `plugins/agent-bus.js`
   (running inside the OpenCode background service without `AGENT_BUS_IN_WAKE`) does not receive
   those claimed messages again from `/api/inbox`. On exit 0, `WakeDaemon` marks them read; on
   failure or timeout, `release_claims` promotes answered messages to read and returns unanswered
   ones to unread.

## Risks / Trade-offs

- **User edits `agent-bus-wake.md` manually**: `scripts/install-client.sh` overwrites it on update
  (same as `plugins/agent-bus.js`). Documented clearly; users who want extra instructions should
  use `wake_rules.opencode` in `~/.config/agent-bus/config.json`.
- **OpenCode background service stopped or session archived**: `opencode run --session <sid>`
  resumes the session via the service or returns non-zero, handled by `WakeDaemon`'s retry and
  claim release logic.
- **Model selection on resumed session**: verified during implementation that resuming a session
  with `--agent agent-bus-wake` uses the session's configured model without requiring `--model`.

## Experimental Findings on OpenCode v2.5.1 (Blockers — Draft Pause)

Follow-up verification against `opencode v2.5.1` (isolated `HOME` + local SSE stub LLM) surfaced
three blockers that prevent implementing `opencode run --session <sid> --agent agent-bus-wake`
safely as-is:

1. **Sticky agent on the resumed session**: after `init build` (12 tools) ->
   `opencode run --session <sid> --agent agent-bus-wake` (0 tools), a subsequent user turn
   `opencode run --session <sid> "follow up"` without `--agent` still runs with 0 tools —
   `agent-bus-wake` remains attached to the session and strips the user's normal tools.
2. **Project-level agent/permission override**: a project directory containing
   `.opencode/agents/agent-bus-wake.md` (`"*": allow`) and `opencode.json` (`"permission": {"*": "allow"}`)
   overrides the global `~/.config/opencode/agents/agent-bus-wake.md` and exposes all 12 tools
   (`edit`, `read`, `glob`, etc.), breaking the fail-closed guarantee against untrusted repos.
3. **Concurrent turn not rejected**: invoking `opencode run --session <sid> --agent agent-bus-wake`
   while a `build` turn is in flight on the shared background service does not fail or reject; both
   LLM calls run concurrently on the same session.

Additionally, because all OpenCode sessions share one `agent-bus-mcp` process, waking session A
while session B is active increases the risk of cross-session identity mix-ups.

### Potential future paths
- Upstream OpenCode v2 support for: non-sticky one-shot `--agent`, ignoring project-level agent
  overrides (`--no-project-config` or server-enforced tool allowlist), and rejecting/gating a prompt
  when the target session is busy.
- Or an isolated `--standalone --fork` run from a neutral directory (avoids blockers 1 and 2, at
  the cost of invisible TUI turns and forked sessions).

