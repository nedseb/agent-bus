#!/usr/bin/env bash
set -euo pipefail

# Build the agent-bus extension for VS Code and install it. It wakes nothing until you change its setting.
# Usage: ./scripts/install-vscode-extension.sh

REPO_DIR="$(cd "$(dirname "$0")/.." && pwd)"

if ! command -v code >/dev/null; then
  echo "[agent-bus] VS Code extension not installed: the \`code\` command is missing."
  echo "  Add it to your PATH, then run: $REPO_DIR/scripts/install-vscode-extension.sh"
  exit 0
fi

VERSION="$(git -C "$REPO_DIR" describe --tags --abbrev=0 --match 'v[0-9]*' 2>/dev/null || echo v0.0.0)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

# A .vsix file is a zip archive: build it here rather than require Node.js on the machine.
python3 - "$REPO_DIR/vscode-extension" "$WORK/agent-bus.vsix" "${VERSION#v}" <<'PY'
import json, sys, zipfile
from pathlib import Path
from xml.sax.saxutils import quoteattr

source, target, version = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
package = json.loads((source / "package.json").read_text(encoding="utf-8"))
package["version"] = version

manifest = f"""<?xml version="1.0" encoding="utf-8"?>
<PackageManifest Version="2.0.0" xmlns="http://schemas.microsoft.com/developer/vsx-schema/2011">
  <Metadata>
    <Identity Language="en-US" Id={quoteattr(package["name"])} Version={quoteattr(version)} Publisher={quoteattr(package["publisher"])}/>
    <DisplayName>{package["displayName"]}</DisplayName>
    <Description>{package["description"]}</Description>
    <Properties>
      <Property Id="Microsoft.VisualStudio.Code.Engine" Value={quoteattr(package["engines"]["vscode"])}/>
    </Properties>
  </Metadata>
  <Installation><InstallationTarget Id="Microsoft.VisualStudio.Code"/></Installation>
  <Dependencies/>
  <Assets><Asset Type="Microsoft.VisualStudio.Code.Manifest" Path="extension/package.json" Addressable="true"/></Assets>
</PackageManifest>
"""
types = """<?xml version="1.0" encoding="utf-8"?>
<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">
  <Default Extension=".json" ContentType="application/json"/>
  <Default Extension=".js" ContentType="application/javascript"/>
  <Default Extension=".vsixmanifest" ContentType="text/xml"/>
</Types>
"""
with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as vsix:
    vsix.writestr("[Content_Types].xml", types)
    vsix.writestr("extension.vsixmanifest", manifest)
    vsix.writestr("extension/package.json", json.dumps(package, indent=2) + "\n")
    for script in sorted(source.glob("*.js")):
        vsix.write(script, f"extension/{script.name}")
PY

if output="$(code --install-extension "$WORK/agent-bus.vsix" --force 2>&1)"; then
  echo "[agent-bus] VS Code extension ${VERSION} installed. Reload the open windows to load it (Developer: Reload Window)."
  echo "  It is off: set \`agentBus.wakeCopilot\` in the VS Code settings to let agents wake idle Copilot chats."
else
  echo "[agent-bus] WARNING: VS Code refused the extension; the rest of the installation is not affected."
  printf '%s\n' "$output" | sed 's/^/  /'
fi
