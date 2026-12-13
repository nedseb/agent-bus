## 1. Restricted wake agent template and daemon support

- [ ] 1.1 Add failing unit tests in `tests/test_agent_bus.py` covering: `opencode` in `WAKEABLE_CLIENTS`, `WakeDaemon` invoking `opencode run --session <sid> --agent agent-bus-wake <prompt>`, `_resolve_bin("opencode")` finding `~/.opencode/bin/opencode`, `build_wake_prompt(..., client_type="opencode")`, and `agent-bus-watch` refusal text mentioning `agent-bus-wake`.
- [ ] 1.2 Add `config/opencode-agent-wake.md` with `mode: primary`, `hidden: true`, `"*": deny`, `"agent-bus_*": allow`, and `"agent-bus_bus_wait_for_message": deny`.
- [ ] 1.3 Add `"opencode"` to `WAKEABLE_CLIENTS` in `agent_bus/topics.py`.
- [ ] 1.4 Update `agent_bus/wake_daemon.py` to resolve `opencode` (including `~/.opencode/bin/opencode`), support `--opencode-bin` / `opencode_bin`, build the `opencode` wake prompt context, and run `opencode run --session <sid> --agent agent-bus-wake <prompt>`.
- [ ] 1.5 Update `agent_bus/watch.py` so the refusal message for `opencode` mentions `agent-bus-wake` (matching Codex and Copilot CLI).

## 2. Installer and end-to-end verification

- [ ] 2.1 Add failing tests in `tests/test_install.py` verifying that `scripts/install-client.sh --only opencode` installs `$OPENCODE_CONFIG_DIR/agents/agent-bus-wake.md` (including when `opencode.json` is JSONC) and that `install.sh` enables `agent-bus-wake.service` when OpenCode is detected.
- [ ] 2.2 Update `scripts/install-client.sh` to install `agents/agent-bus-wake.md` and run a best-effort `opencode reload`, and update `install.sh` to include `opencode` in `has_wake`.
- [ ] 2.3 Run a real end-to-end verification against local `opencode v2.5+` (isolated `HOME` and bus) confirming that `agent-bus-wake` wakes an idle session with only `agent-bus` MCP tools (excluding `bus_wait_for_message`), delivers the reply, and fails closed if `agent-bus-wake.md` is absent.

## 3. Documentation, archive, and CI

- [ ] 3.1 Update `README.md` to document automatic restricted wake-up for OpenCode (`agents/agent-bus-wake.md`, `wake_rules.opencode`, and `agent-bus-wake`).
- [ ] 3.2 Archive the OpenSpec change (`openspec/changes/opencode-wake` -> `openspec/changes/archive/2026-12-13-opencode-wake`) and update `openspec/specs/opencode/spec.md`.
- [ ] 3.3 Run `make ci` (lint, types, shellcheck, actionlint, openspec validate, unit and page tests) and verify everything passes.
