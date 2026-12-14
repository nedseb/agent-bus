"""Tests for install.sh, in a temporary HOME with a fake systemctl and a local release repository."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parent.parent
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]


class InstallTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.home = base / "home"
        self.repo = base / "repo"
        self.clone = self.home / ".local/share/agent-bus-src"
        self.config = self.home / ".config/agent-bus/config.json"
        self.token = self.home / ".config/agent-bus/token"
        self.unit = self.home / ".config/systemd/user/agent-bus.service"
        (self.home / ".claude").mkdir(parents=True)

        stubs = base / "stubs"
        stubs.mkdir()
        self.calls = base / "systemctl.log"
        (stubs / "systemctl").write_text(f'#!/bin/sh\necho "$@" >> "{self.calls}"\n')
        (stubs / "systemctl").chmod(0o755)
        # Never the real VS Code of the machine that runs the tests
        self.vsix = base / "installed.vsix"
        (stubs / "code").write_text(f'#!/bin/sh\n[ "$1" = --install-extension ] && cp "$2" "{self.vsix}"\n')
        (stubs / "code").chmod(0o755)
        for name in ("git", "python3"):
            (stubs / name).symlink_to(str(shutil.which(name)))
        self.env = {
            "HOME": str(self.home),
            "PATH": f"{stubs}:/usr/bin:/bin",
            "AGENT_BUS_REPO": str(self.repo),
            "GIT_CONFIG_GLOBAL": os.devnull,
        }

        self.repo.mkdir()
        for name in ("agent_bus", "bin", "config", "scripts", "vscode-extension"):
            shutil.copytree(ROOT / name, self.repo / name, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(ROOT / ".gitignore", self.repo)
        self.git("init", "-q", "-b", "main")
        self.release("v1.9.0")

    def git(self, *args: str) -> None:
        subprocess.run([*GIT, *args], cwd=self.repo, check=True, capture_output=True)

    def release(self, tag: str) -> None:
        (self.repo / "RELEASE").write_text(tag)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", tag)
        self.git("tag", tag)

    def install(self, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        # Piped into bash like `curl | bash`, without a terminal.
        return subprocess.run(
            ["bash", "-s", "--", *args],
            input=(ROOT / "install.sh").read_text(),
            env=self.env | env,
            capture_output=True,
            text=True,
            start_new_session=True,
            timeout=60,
        )

    def test_install_then_update_keeps_configuration(self) -> None:
        first = self.install("--port", "1")
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertEqual((self.clone / "RELEASE").read_text(), "v1.9.0")
        self.assertEqual(json.loads(self.config.read_text())["url"], "http://127.0.0.1:1")
        self.assertIn("--port 1", self.unit.read_text())
        self.assertTrue((self.home / ".claude/settings.json").is_file())
        self.assertTrue(os.access(self.home / ".local/bin/agent-bus-open", os.X_OK))
        self.assertFalse((self.home / ".codex").exists() or (self.home / ".gemini").exists())

        token = self.token.read_text()
        self.config.write_text(json.dumps(json.loads(self.config.read_text()) | {"wake_rules": {"all": ["x"]}}))
        self.release("v1.10.0")
        second = self.install()
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual((self.clone / "RELEASE").read_text(), "v1.10.0")
        self.assertEqual(self.token.read_text(), token)
        self.assertIn("--port 1", self.unit.read_text())
        config = json.loads(self.config.read_text())
        self.assertEqual((config["url"], config["wake_rules"]), ("http://127.0.0.1:1", {"all": ["x"]}))

    def test_client_only_machine_never_installs_a_server(self) -> None:
        refused = self.install("--url", "http://127.0.0.1:1")
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("AGENT_BUS_TOKEN", refused.stderr)

        first = self.install("--url", "http://127.0.0.1:1", AGENT_BUS_TOKEN="secret")
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertNotIn("secret", first.stdout + first.stderr)
        self.assertEqual(self.token.read_text(), "secret\n")
        self.assertEqual(self.token.stat().st_mode & 0o777, 0o600)

        second = self.install()
        self.assertEqual(second.returncode, 0, second.stderr)
        self.assertEqual(json.loads(self.config.read_text())["url"], "http://127.0.0.1:1")
        self.assertFalse(self.unit.exists())

    def test_reinstall_keeps_hooks_sharing_an_entry(self) -> None:
        mine = {"type": "command", "command": "/usr/bin/my-own-hook"}
        old = {"type": "command", "command": "/old/agent-bus-hook --client x"}
        files = [self.home / ".claude/settings.json", self.home / ".codex/hooks.json"]
        (self.home / ".codex").mkdir()
        for path in files:
            path.write_text(json.dumps({"hooks": {"Stop": [{"hooks": [old, mine]}, {"hooks": [old]}]}}))

        result = self.install("--port", "1")
        self.assertEqual(result.returncode, 0, result.stderr)
        for path in files:
            entries = json.loads(path.read_text())["hooks"]["Stop"]
            self.assertEqual(entries[0], {"hooks": [mine]})
            self.assertEqual(len(entries), 2)
            self.assertIn("agent-bus-hook", entries[1]["hooks"][0]["command"])

    def test_antigravity_reports_the_start_and_the_end_of_a_turn(self) -> None:
        (self.home / ".gemini/antigravity").mkdir(parents=True)
        path = self.home / ".gemini/config/hooks.json"
        path.parent.mkdir()
        mine = {"Stop": [{"type": "command", "command": "/usr/bin/my-own-hook"}]}
        path.write_text(json.dumps({"mine": mine}))
        result = self.install("--port", "1")
        self.assertEqual(result.returncode, 0, result.stderr)
        hooks = json.loads(path.read_text())
        self.assertEqual(hooks["mine"], mine)
        self.assertEqual(sorted(hooks["agent-bus-inbox"]), ["PreInvocation", "Stop"])
        for handlers in hooks["agent-bus-inbox"].values():
            self.assertIn("agent-bus-hook --client antigravity", handlers[0]["command"])

    def test_uses_its_own_code_whatever_the_current_directory_is(self) -> None:
        self.assertEqual(self.install("--port", "1").returncode, 0)
        other = self.home / "other-clone"
        (other / "agent_bus").mkdir(parents=True)
        (other / "agent_bus/__init__.py").write_text("raise SystemExit('wrong code')\n")
        script = self.clone / "scripts/install-client.sh"
        result = subprocess.run([script, "--only", "claude"], env=self.env, cwd=other, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_refuses_to_touch_a_development_clone(self) -> None:
        self.assertEqual(self.install("--port", "1").returncode, 0)
        subprocess.run([*GIT, "switch", "-q", "-c", "feat/x"], cwd=self.clone, check=True)
        on_branch = self.install()
        self.assertNotEqual(on_branch.returncode, 0)
        self.assertIn("on a branch", on_branch.stderr)

        elsewhere = self.install(AGENT_BUS_DIR=str(self.home / "other"))
        self.assertNotEqual(elsewhere.returncode, 0)
        self.assertIn("already installed from", elsewhere.stderr)
        self.assertFalse((self.home / "other").exists())

    def test_install_configures_copilot_cli_and_preserves_existing_mcp(self) -> None:
        stubs = Path(self.env["PATH"].split(":")[0])
        fake_cli = stubs / "copilot"
        fake_cli.write_text("#!/bin/sh\nexit 0\n")
        fake_cli.chmod(0o755)
        copilot_dir = self.home / "custom-copilot-home"
        copilot_dir.mkdir()
        mcp_path = copilot_dir / "mcp-config.json"
        mcp_path.write_text(json.dumps({"mcpServers": {"other": {"command": "echo"}}}))

        res = self.install("--port", "1", COPILOT_HOME=str(copilot_dir))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("copilot-cli", res.stdout)
        self.assertFalse((self.home / ".copilot").exists())

        mcp = json.loads(mcp_path.read_text())
        self.assertIn("other", mcp["mcpServers"])
        self.assertEqual(mcp["mcpServers"]["agent-bus"]["args"], ["--client", "copilot-cli"])

        hooks_path = copilot_dir / "hooks/agent-bus.json"
        self.assertTrue(hooks_path.is_file())
        hooks = json.loads(hooks_path.read_text())
        self.assertEqual(hooks["version"], 1)
        self.assertIn("sessionStart", hooks["hooks"])
        self.assertIn("userPromptSubmitted", hooks["hooks"])
        self.assertEqual(hooks["hooks"]["postToolUse"][0]["matcher"], ".*")
        self.assertEqual(hooks["hooks"]["agentStop"][0]["timeoutSec"], 5)
        self.assertIn("--client copilot-cli", hooks["hooks"]["agentStop"][0]["bash"])

    def test_install_configures_copilot_vscode_via_unified_copilot_home(self) -> None:
        # Remove .claude and put a VS Code copilot-shim in stubs/ (masking any system /usr/bin/copilot)
        (self.home / ".claude").rmdir()
        stubs = Path(self.env["PATH"].split(":")[0])
        shim_dir = stubs / "copilot-shim"
        shim_dir.mkdir()
        shim_bin = shim_dir / "copilot"
        shim_bin.write_text("#!/bin/sh\nexit 0\n")
        shim_bin.chmod(0o755)
        (stubs / "copilot").symlink_to(shim_bin)

        vscode_dir = self.home / "custom-vscode-user"
        vscode_dir.mkdir()
        copilot_dir = self.home / "unified-copilot-home"

        # First install + second install (update after COPILOT_HOME already exists):
        # both MUST select copilot-vscode (never copilot-cli) and never enable agent-bus-wake.
        for args in (("--port", "1"), ()):
            res = self.install(*args, VSCODE_USER_DIR=str(vscode_dir), COPILOT_HOME=str(copilot_dir))
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("Configured: copilot-vscode", res.stdout)
            self.assertNotIn("copilot-cli", res.stdout)
            self.assertFalse((self.home / ".config/systemd/user/agent-bus-wake.service").exists())

        self.assertTrue((copilot_dir / "mcp-config.json").is_file())
        self.assertTrue((copilot_dir / "hooks/agent-bus.json").is_file())
        self.assertFalse((vscode_dir / "mcp.json").exists())
        self.assertFalse((vscode_dir / "agent-bus-hooks.json").exists())
        self.assertFalse((vscode_dir / "settings.json").exists())

    def vscode_extension(self) -> dict[str, Any]:
        with zipfile.ZipFile(self.vsix) as vsix:
            self.assertIsNone(vsix.testzip())
            package = json.loads(vsix.read("extension/package.json"))
            manifest = ElementTree.fromstring(vsix.read("extension.vsixmanifest"))
            self.assertIn(f"extension/{package['main'].removeprefix('./')}", vsix.namelist())
            self.assertIn("extension/wake.js", vsix.namelist())
        identity = next(element for element in manifest.iter() if element.tag.endswith("Identity"))
        self.assertEqual(identity.get("Version"), package["version"])
        return dict(package)

    def test_vscode_extension_follows_the_version_of_agent_bus(self) -> None:
        self.assertEqual(self.install("--port", "1").returncode, 0)
        package = self.vscode_extension()
        self.assertEqual(package["version"], "1.9.0")
        self.assertEqual(
            package["contributes"]["configuration"]["properties"]["agentBus.wakeCopilot"]["default"], "off"
        )
        self.release("v1.10.0")
        self.assertEqual(self.install().returncode, 0)
        self.assertEqual(self.vscode_extension()["version"], "1.10.0")

    def test_vscode_extension_is_optional(self) -> None:
        stubs = Path(self.env["PATH"].split(":")[0])
        script = self.repo / "scripts/install-vscode-extension.sh"
        (stubs / "code").write_text("#!/bin/sh\necho 'not compatible'\nexit 1\n")
        refused = self.install("--port", "1")
        self.assertEqual(refused.returncode, 0, refused.stderr)
        self.assertIn("not compatible", refused.stdout)

        # Without `code`, whatever this machine has in /usr/bin
        (stubs / "code").unlink()
        for name in ("bash", "dirname"):
            (stubs / name).symlink_to(str(shutil.which(name)))
        missing = subprocess.run([script], env=self.env | {"PATH": str(stubs)}, capture_output=True, text=True)
        self.assertEqual(missing.returncode, 0, missing.stderr)
        self.assertIn(f"then run: {script}", missing.stdout)

    def test_install_configures_opencode_plugin_and_preserves_jsonc(self) -> None:
        (self.home / ".claude").rmdir()
        # Mask any system /usr/bin/copilot with a copilot-shim so only opencode is detected
        stubs = Path(self.env["PATH"].split(":")[0])
        shim_dir = stubs / "copilot-shim"
        shim_dir.mkdir()
        shim_bin = shim_dir / "copilot"
        shim_bin.write_text("#!/bin/sh\nexit 0\n")
        shim_bin.chmod(0o755)
        (stubs / "copilot").symlink_to(shim_bin)

        # Simulate default OpenCode install at ~/.opencode/bin/opencode
        oc_bin_dir = self.home / ".opencode/bin"
        oc_bin_dir.mkdir(parents=True)
        oc_bin = oc_bin_dir / "opencode"
        oc_bin.write_text("#!/bin/sh\nexit 0\n")
        oc_bin.chmod(0o755)

        oc_cfg_dir = self.home / "custom-opencode-cfg"
        oc_cfg_dir.mkdir()
        cfg_path = oc_cfg_dir / "opencode.json"
        cfg_path.write_text(json.dumps({"mcp": {"other": {"type": "local", "command": ["echo"]}}}))

        res = self.install("--port", "1", OPENCODE_CONFIG_DIR=str(oc_cfg_dir))
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("opencode", res.stdout)
        # OpenCode has no cold wake-up yet, so agent-bus-wake must not be enabled for OpenCode alone
        self.assertFalse((self.home / ".config/systemd/user/agent-bus-wake.service").exists())

        cfg = json.loads(cfg_path.read_text())
        self.assertIn("other", cfg["mcp"])
        self.assertEqual(cfg["mcp"]["agent-bus"]["type"], "local")
        self.assertEqual(cfg["mcp"]["agent-bus"]["command"][-2:], ["--client", "opencode"])

        plugin_path = oc_cfg_dir / "plugins/agent-bus.js"
        self.assertTrue(plugin_path.is_file())
        plugin_text = plugin_path.read_text()
        self.assertIn("agent-bus-hook", plugin_text)
        self.assertIn('id: "agent-bus"', plugin_text)
        self.assertIn('tool.hook("execute.after"', plugin_text)

        # JSONC file with comments must NEVER be overwritten
        jsonc_dir = self.home / "jsonc-opencode-cfg"
        jsonc_dir.mkdir()
        raw_jsonc = '{\n  // user comment\n  "mcp": {}\n}\n'
        (jsonc_dir / "opencode.json").write_text(raw_jsonc)
        res_jsonc = self.install(OPENCODE_CONFIG_DIR=str(jsonc_dir))
        self.assertEqual(res_jsonc.returncode, 0, res_jsonc.stderr)
        self.assertEqual((jsonc_dir / "opencode.json").read_text(), raw_jsonc)
        self.assertIn("agent-bus-mcp", res_jsonc.stdout + res_jsonc.stderr)
        self.assertTrue((jsonc_dir / "plugins/agent-bus.js").is_file())


if __name__ == "__main__":
    unittest.main()
