# Design: GitHub Copilot in VS Code (`copilot-vscode`)

## Key Decisions

1. **Unified `~/.copilot/` configuration (VS Code 1.150+)**
   - VS Code 1.150 deprecates `~/.config/Code/User/mcp.json` and `chat.hookFilesLocations` in favor
     of the unified `$COPILOT_HOME` (`~/.copilot/mcp-config.json` and
     `~/.copilot/hooks/agent-bus.json`).
   - Sharing one config avoids migration warnings and duplicate hook invocations.

2. **Automatic `copilot-runtime` detection**
   - Under VS Code 1.150+, both `agent-bus-mcp` and `agent-bus-hook` are spawned by
     `copilot-runtime`. Standalone Copilot CLI reports `MainThread` in `/proc/<pid>/stat`.
   - `resolve_copilot_client()` switches `copilot-cli` to `copilot-vscode` when `copilot-runtime`
     is in the `/proc` ancestor chain, and `detect_ancestor_scope("copilot-vscode")` targets
     `copilot-runtime`.
   - `copilot-vscode` stays out of `WAKEABLE_CLIENTS` and is refused by `agent-bus-watch`.

3. **Accurate CLI vs VS Code detection in `install.sh`**
   - VS Code packages install a `/usr/bin/copilot` symlink pointing to `.../copilot-shim/copilot`,
     and the first install creates `~/.copilot`.
   - `has_copilot_cli()` resolves `command -v copilot` with `readlink -f` and excludes
     `*copilot-shim*`, without relying on `~/.copilot` directory existence.
   - `install.sh` tracks `has_wake` so `agent-bus-wake.service` is only enabled/restarted when at
     least one wakeable client (`claude`, `codex`, `copilot-cli`) is present.
