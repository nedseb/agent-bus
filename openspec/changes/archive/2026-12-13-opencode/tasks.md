# Tasks: OpenCode (`opencode`)

- [x] 1. Add tests for `opencode` across hook, watcher refusal, installer (JSONC safety, `~/.opencode/bin/opencode` detection, no wake service for OpenCode alone), and web UI (`tests/test_agent_bus.py`, `tests/test_install.py`, `tests/web/logic.test.mjs`).
- [x] 2. Add `opencode` support in `agent_bus/config.py`, `agent_bus/hook.py`, `agent_bus/watch.py`, and `agent_bus/mcp_server.py` (keeping `opencode` out of `WAKEABLE_CLIENTS`).
- [x] 3. Add the zero-dependency OpenCode v2 ESM plugin (`config/opencode-plugin.js`) and installer support in `scripts/install-client.sh` (`--only opencode`) and `install.sh`.
- [x] 4. Add `OpenCode` display label and styling in `agent_bus/web/logic.js`, `agent_bus/web/app.js`, and `agent_bus/web/style.css`.
- [x] 5. Document OpenCode v2 support and limits in `README.md`.
- [x] 6. Verify end-to-end against real `opencode v2.5.1` in an isolated HOME, run full local CI checks, and archive the OpenSpec change.
