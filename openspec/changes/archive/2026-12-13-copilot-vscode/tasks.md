# Tasks: GitHub Copilot in VS Code (`copilot-vscode`)

- [x] 1. Add tests for `copilot-vscode` auto-detection under `copilot-runtime`, hook/MCP identity sharing, watcher refusal, `install.sh` shim/repeat-install detection, and web UI (`tests/test_agent_bus.py`, `tests/test_install.py`, `tests/web/logic.test.mjs`).
- [x] 2. Implement `is_launched_by_vscode()` and `resolve_copilot_client()` in `agent_bus/config.py`, wire them into `agent_bus/hook.py` and `agent_bus/mcp_server.py`, and refuse `copilot-vscode` in `agent_bus/watch.py`.
- [x] 3. Update `scripts/install-client.sh` (`--only copilot-vscode` sharing `$COPILOT_HOME`) and `install.sh` (`has_copilot_cli` filtering `copilot-shim`, `has_wake` guard).
- [x] 4. Add `Copilot (VS Code)` display label and styling in `agent_bus/web/logic.js`, `agent_bus/web/app.js`, and `agent_bus/web/style.css`.
- [x] 5. Document `copilot-vscode` and its shared-runtime limits in `README.md`.
- [x] 6. Run full local CI checks (`make format`, `ruff`, `mypy`, `shellcheck`, `actionlint`, `openspec validate --all --strict --no-interactive`, Python and Node.js tests) and archive the OpenSpec change.
