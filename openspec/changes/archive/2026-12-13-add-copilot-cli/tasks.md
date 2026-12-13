# Tasks: Add GitHub Copilot CLI support (`copilot-cli`)

- [x] 1. Add failing unit tests in `tests/test_agent_bus.py` for `copilot-cli` (session isolation in same cwd, `userPromptSubmitted`/`postToolUse`/`agentStop` hooks with `sessionId` & `additionalContext`, restricted cold wake-up with `--allow-tool agent-bus --deny-tool shell --deny-tool write`, and `agent-bus-watch` exit 2 refusal).
- [x] 2. Implement `copilot-cli` support in `agent_bus/config.py`, `agent_bus/hook.py`, `agent_bus/topics.py`, `agent_bus/wake_daemon.py`, `agent_bus/watch.py`, and `agent_bus/mcp_server.py` so the new unit tests pass.
- [x] 3. Add failing installer tests in `tests/test_install.py` for `copilot-cli` auto-detection, `~/.copilot/mcp-config.json` preservation, and `~/.copilot/hooks/agent-bus.json` creation/idempotency.
- [x] 4. Implement `copilot-cli` installation in `scripts/install-client.sh` and auto-detection in `install.sh` so installer tests pass.
- [x] 5. Update `README.md` with Copilot CLI support and delivery matrix.
- [x] 6. Run `make ci` (lint, format, mypy, shellcheck, actionlint, openspec validate, unittest) and ensure every check is green.
