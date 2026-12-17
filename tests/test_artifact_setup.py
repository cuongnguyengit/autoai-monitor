"""Install into a private fixture with no network, CLI or desktop access."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sessionmap import artifact_setup as setup, codex_chat  # noqa: E402


class ArtifactSetupTest(unittest.TestCase):
    def setUp(self):
        area = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = area / "Dự án thử"
        self.root.mkdir()
        self.enterContext(patch.object(setup, "_base", return_value=area / "runtime"))
        self.enterContext(patch.object(setup.shutil, "which", return_value="node"))
        self.enterContext(patch.object(setup, "_install_runtime"))
        self.enterContext(patch("builtins.print"))
        cli = setup._runtime() / setup._CLI
        cli.parent.mkdir(parents=True)
        cli.touch()
        (setup._runtime() / "monitor.mjs").write_bytes(setup.resource("monitor.mjs"))
        self.probe = self.enterContext(patch.object(setup.subprocess, "run",
            return_value=subprocess.CompletedProcess([], 0, stdout=b'{"artifacts":[]}')))

    def test_update_preserves_other_servers_and_second_run_is_noop(self):
        toml = self.root / ".codex/config.toml"
        toml.parent.mkdir()
        previous = '# keep this\n[mcp_servers.custom]\ncommand="example"\n'
        toml.write_text(previous, encoding="utf8")
        mcp = self.root / ".mcp.json"
        mcp.write_text('{"mcpServers":{"other":{"command":"test"}},"unrelated":true}')
        setup.setup_artifacts(self.root)
        self.assertTrue(setup.installed(self.root))
        self.assertTrue(toml.read_text(encoding="utf8").startswith(previous))
        servers = tomllib.loads(toml.read_text(encoding="utf8"))["mcp_servers"]
        self.assertEqual(servers["custom"]["command"], "example")
        self.assertEqual(servers["open-artifacts"]["args"], setup.command(self.root)[1:])
        data = json.loads(mcp.read_bytes())
        self.assertTrue(data["unrelated"])
        self.assertEqual(data["mcpServers"]["other"], {"command": "test"})
        self.assertEqual(data["mcpServers"]["open-artifacts"]["args"], setup.command(self.root, "claude-code")[1:])
        for prefix in (".agents", ".claude"):
            folder = self.root / prefix / "skills/artifact"
            self.assertEqual((folder / "SKILL.md").read_bytes(), setup.resource("artifact/SKILL.md"))
            self.assertTrue((folder / "scripts/call.mjs").is_file())
        self.assertEqual(setup._configs(self.root), [])
        port = setup.port_for(self.root)
        setup.setup_artifacts(self.root)
        self.assertEqual(setup.port_for(self.root), port)
        self.assertEqual(len(list(setup._profile(self.root).parent.glob("before-*"))), 1)
        config = codex_chat._artifact_server(self.root)
        self.assertEqual(config["enabled_tools"], ["Artifact", "ArtifactData", "ArtifactComments"])

    def test_conflicting_project_config_does_not_partially_install(self):
        path = self.root / ".codex/config.toml"
        path.parent.mkdir()
        raw = b'[mcp_servers.open-artifacts]\ncommand="custom"\n'
        path.write_bytes(raw)
        with self.assertRaisesRegex(ValueError, "open-artifacts"):
            setup.setup_artifacts(self.root)
        self.assertEqual(path.read_bytes(), raw)
        self.assertFalse((self.root / ".mcp.json").exists())
        self.probe.assert_not_called()

    def test_custom_skill_is_preserved(self):
        guide = self.root / ".claude/skills/artifact/SKILL.md"
        guide.parent.mkdir(parents=True)
        guide.write_bytes(b"custom")
        with self.assertRaisesRegex(ValueError, "skill"):
            setup.setup_artifacts(self.root)
        self.assertEqual(guide.read_bytes(), b"custom")
        self.assertFalse((self.root / ".agents").exists())

    def test_duplicate_json_keys_are_rejected(self):
        (self.root / ".mcp.json").write_bytes(b'{"mcpServers":{},"mcpServers":{}}')
        with self.assertRaises(ValueError):
            setup.setup_artifacts(self.root)
        self.probe.assert_not_called()

    def test_failed_daemon_does_not_register_clients(self):
        self.probe.side_effect = subprocess.TimeoutExpired("node", 40)
        with self.assertRaises(RuntimeError):
            setup.setup_artifacts(self.root)
        self.assertFalse(setup.installed(self.root))
        self.assertEqual(list(self.root.iterdir()), [])
