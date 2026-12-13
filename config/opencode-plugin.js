// agent-bus plugin for OpenCode v2 (zero external dependencies).
// Installed to ~/.config/opencode/plugins/agent-bus.js by scripts/install-client.sh.

import { execFileSync } from "node:child_process";
import os from "node:os";
import path from "node:path";

const HOOK_BIN =
  process.env.AGENT_BUS_HOOK || path.join(os.homedir(), ".local", "bin", "agent-bus-hook");

function runBusHook(payload) {
  try {
    const raw = execFileSync(HOOK_BIN, ["--client", "opencode"], {
      input: JSON.stringify(payload),
      encoding: "utf-8",
      timeout: 5000,
      stdio: ["pipe", "pipe", "ignore"],
    }).trim();
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    return parsed?.hookSpecificOutput?.additionalContext || parsed?.additionalContext || null;
  } catch {
    return null;
  }
}

export default {
  id: "agent-bus",
  async setup(ctx) {
    const cwd = ctx?.location?.directory || process.cwd();
    const stop = new AbortController();

    const afterHandle = await ctx.tool.hook("execute.after", (event) => {
      if (event?.status !== "completed") return;
      const sessionId = event?.sessionID || event?.session?.id || "";
      const notice = runBusHook({
        session_id: sessionId,
        hook_event_name: "PostToolUse",
        cwd,
      });
      if (!notice || !event.result) return;
      if (typeof event.result.content === "string") {
        event.result = { ...event.result, content: `${event.result.content}\n\n${notice}` };
      } else if (Array.isArray(event.result.content)) {
        event.result = {
          ...event.result,
          content: [...event.result.content, { type: "text", text: notice }],
        };
      }
    });

    (async () => {
      const types = [
        "session.execution.started",
        "session.execution.succeeded",
        "session.execution.failed",
        "session.execution.interrupted",
      ];
      for await (const ev of ctx.event.subscribe({ types, signal: stop.signal })) {
        const sessionId = ev?.sessionID || ev?.data?.sessionID || ev?.properties?.sessionID || "";
        if (ev?.type === "session.execution.started") {
          const notice = runBusHook({
            session_id: sessionId,
            hook_event_name: "UserPromptSubmit",
            cwd,
          });
          if (notice && sessionId && ctx.session?.synthetic) {
            try {
              await ctx.session.synthetic({ sessionID: sessionId, text: notice });
            } catch {
              // Ignore if the session cannot accept synthetic messages right now.
            }
          }
        } else {
          runBusHook({
            session_id: sessionId,
            hook_event_name: "Stop",
            cwd,
          });
        }
      }
    })().catch(() => {});

    return () => {
      stop.abort();
      afterHandle?.dispose?.();
    };
  },
};
