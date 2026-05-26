"""End-to-end smoke test: install a fixture into a tmp HOME and assert layout."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lib import frontmatter as fm  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures"
INSTALLER = ROOT / "bin" / "install.py"


def run(env_home: Path, *args: str, expect_code=None) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["HOME"] = str(env_home)
    p = subprocess.run(
        ["python3", str(INSTALLER), *args],
        capture_output=True, text=True, env=env, cwd=str(env_home),
    )
    if expect_code is not None:
        if p.returncode != expect_code:
            raise AssertionError(
                f"expected exit {expect_code}, got {p.returncode}\n"
                f"stdout: {p.stdout}\nstderr: {p.stderr}"
            )
    return p


class SmokeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="installer-test-")
        self.home = Path(self.tmp)
        self.cursor = self.home / ".cursor"

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_install_single_claude(self):
        p = run(self.home, str(FIXTURES / "single-claude"), expect_code=3)
        # Exit 3 because we have warnings (agent tools dropped + hooks skipped).
        install_dir = self.cursor / "plugins" / "local" / "demo-claude"
        self.assertTrue(install_dir.exists(), f"missing {install_dir}; stderr={p.stderr}")

        # Skill copied with `paths:` lifted to description.
        skill_md = install_dir / "skills" / "greeter" / "SKILL.md"
        self.assertTrue(skill_md.exists())
        meta, _body = fm.split(skill_md.read_text())
        self.assertEqual(meta["name"], "greeter")
        self.assertIn("files matching", meta["description"])
        self.assertNotIn("paths", meta)

        # Flat command stays as a command.
        cmd_md = install_dir / "commands" / "info.md"
        self.assertTrue(cmd_md.exists())

        # $ARGUMENTS command becomes a skill with disable-model-invocation.
        echo_skill = install_dir / "skills" / "echo" / "SKILL.md"
        self.assertTrue(echo_skill.exists(), "expected /echo to install as a skill")
        echo_meta, echo_body = fm.split(echo_skill.read_text())
        self.assertEqual(echo_meta["name"], "echo")
        self.assertIs(echo_meta["disable-model-invocation"], True)
        self.assertIn("positional-arg prologue", echo_body)
        self.assertIn("$ARGUMENTS", echo_body)

        # Agent installed with readonly:true (tools were Read/Grep/Glob).
        agent_md = install_dir / "agents" / "researcher.md"
        self.assertTrue(agent_md.exists())
        a_meta, _ = fm.split(agent_md.read_text())
        self.assertIs(a_meta.get("readonly"), True)

        # Hooks SKIPPED (no --allow-hooks).
        self.assertFalse((install_dir / "hooks" / "hooks.json").exists())

        # MCP merged.
        mcp = self.cursor / "mcp.json"
        self.assertTrue(mcp.exists())
        data = json.loads(mcp.read_text())
        self.assertIn("figma", data.get("mcpServers", {}))

        # State present.
        state = self.cursor / "plugins" / "local" / "_installer" / "state" / "installed.json"
        self.assertTrue(state.exists())
        sdata = json.loads(state.read_text())
        self.assertIn("demo-claude", sdata["plugins"])

        # inverse_map.json present.
        inv = install_dir / ".installer" / "inverse_map.json"
        self.assertTrue(inv.exists())

    def test_dry_run_writes_nothing(self):
        run(self.home, str(FIXTURES / "single-claude"), "--dry-run")
        install_dir = self.cursor / "plugins" / "local" / "demo-claude"
        self.assertFalse(install_dir.exists())
        self.assertFalse((self.cursor / "mcp.json").exists())

    def test_install_with_allow_hooks(self):
        run(self.home, str(FIXTURES / "single-claude"), "--allow-hooks", expect_code=3)
        install_dir = self.cursor / "plugins" / "local" / "demo-claude"
        hooks = install_dir / "hooks" / "hooks.json"
        self.assertTrue(hooks.exists())
        h = json.loads(hooks.read_text())
        self.assertEqual(h["version"], 1)
        # PreToolUse → preToolUse, UserPromptSubmit → beforeSubmitPrompt
        self.assertIn("preToolUse", h)
        self.assertIn("beforeSubmitPrompt", h)

    def test_uninstall_round_trip(self):
        run(self.home, str(FIXTURES / "single-claude"))
        install_dir = self.cursor / "plugins" / "local" / "demo-claude"
        self.assertTrue(install_dir.exists())
        run(self.home, "--uninstall", "demo-claude", expect_code=0)
        self.assertFalse(install_dir.exists())
        mcp = json.loads((self.cursor / "mcp.json").read_text())
        self.assertNotIn("figma", mcp.get("mcpServers", {}))

    def test_builtin_collision_fails_cleanly(self):
        # plugin-b ships /debug → collides with Cursor built-in.
        p = run(self.home, str(FIXTURES / "marketplace-claude"), "--plugin", "plugin-b",
                expect_code=2)
        self.assertIn("debug", p.stderr.lower())

    def test_builtin_collision_resolved_by_rename(self):
        p = run(self.home, str(FIXTURES / "marketplace-claude"),
                "--plugin", "plugin-b", "--rename", "debug=debug-mp")
        self.assertIn(p.returncode, (0, 3))
        cmd = self.cursor / "plugins" / "local" / "plugin-b" / "commands" / "debug-mp.md"
        self.assertTrue(cmd.exists(), f"expected /debug-mp; stderr={p.stderr}")

    def test_native_cursor_pass_through(self):
        p = run(self.home, str(FIXTURES / "native-cursor"))
        self.assertEqual(p.returncode, 0, msg=p.stderr)
        install_dir = self.cursor / "plugins" / "local" / "native-cursor-demo"
        self.assertTrue((install_dir / "skills" / "lite" / "SKILL.md").exists())
        # No INSTALL_NOTES (no translation issues).
        self.assertFalse((install_dir / "INSTALL_NOTES.md").exists())

    def test_marketplace_no_picker_exits_two(self):
        p = run(self.home, str(FIXTURES / "marketplace-claude"))
        self.assertEqual(p.returncode, 2)
        self.assertIn("plugin-a", p.stdout)
        self.assertIn("plugin-b", p.stdout)

    def test_marketplace_all(self):
        # plugin-b ships /debug (collision), so --rename is needed.
        p = run(self.home, str(FIXTURES / "marketplace-claude"),
                "--all", "--rename", "debug=debug-mp")
        self.assertIn(p.returncode, (0, 3), msg=f"stderr={p.stderr}")
        a = self.cursor / "plugins" / "local" / "plugin-a"
        b = self.cursor / "plugins" / "local" / "plugin-b"
        self.assertTrue(a.exists())
        self.assertTrue(b.exists())

    def test_list_after_install(self):
        run(self.home, str(FIXTURES / "single-claude"))
        p = run(self.home, "--list", "--json")
        data = json.loads(p.stdout)
        self.assertIn("demo-claude", data["plugins"])

    def test_rename_applies_to_arg_skill(self):
        # /echo uses $ARGUMENTS and therefore installs as a skill. A rename
        # targeting /echo must take effect on the skill name.
        run(self.home, str(FIXTURES / "single-claude"), "--rename", "echo=shout",
            expect_code=3)
        install_dir = self.cursor / "plugins" / "local" / "demo-claude"
        self.assertFalse((install_dir / "skills" / "echo" / "SKILL.md").exists())
        self.assertTrue((install_dir / "skills" / "shout" / "SKILL.md").exists())
        meta, _ = fm.split((install_dir / "skills" / "shout" / "SKILL.md").read_text())
        self.assertEqual(meta["name"], "shout")
        self.assertIs(meta["disable-model-invocation"], True)

    def test_bare_name_dep_surfaces_as_action(self):
        p = run(self.home, str(FIXTURES / "plugin-with-bare-dep"), "--json")
        # The plugin installs fine; the bare-name dep becomes a follow-up.
        self.assertIn(p.returncode, (0, 3))
        # The --json output emits the result THEN the follow-up payload as a
        # separate JSON object; parse them line-by-line.
        followup_seen = False
        for chunk in p.stdout.split("\n}\n"):
            chunk = chunk.strip()
            if not chunk:
                continue
            if not chunk.endswith("}"):
                chunk = chunk + "\n}"
            try:
                obj = json.loads(chunk)
            except json.JSONDecodeError:
                continue
            if "requires_followup" in obj:
                followup_seen = True
                kinds = [a.get("kind") for a in obj["requires_followup"]]
                self.assertIn("ide_marketplace_dep", kinds)
        self.assertTrue(followup_seen, f"no follow-up emitted; stdout={p.stdout}")

    def test_source_spec_dep_recurses(self):
        # Build a parent plugin whose `dependencies` points at a local path
        # to a second plugin. Both should end up installed.
        import tempfile
        with tempfile.TemporaryDirectory(prefix="dep-test-") as workdir:
            workdir = Path(workdir)
            dep_dir = workdir / "dep-plugin"
            (dep_dir / ".claude-plugin").mkdir(parents=True)
            (dep_dir / ".claude-plugin" / "plugin.json").write_text(
                '{"name": "dep-plugin", "version": "0.0.1"}\n'
            )
            (dep_dir / "skills" / "depk").mkdir(parents=True)
            (dep_dir / "skills" / "depk" / "SKILL.md").write_text(
                "---\nname: depk\ndescription: from a dep.\n---\nBody.\n"
            )

            parent = workdir / "parent-plugin"
            (parent / ".claude-plugin").mkdir(parents=True)
            (parent / ".claude-plugin" / "plugin.json").write_text(
                '{"name": "parent-plugin", "version": "0.0.1", '
                f'"dependencies": ["{dep_dir.as_posix()}"]}}\n'
            )
            (parent / "skills" / "pk").mkdir(parents=True)
            (parent / "skills" / "pk" / "SKILL.md").write_text(
                "---\nname: pk\ndescription: parent skill.\n---\nBody.\n"
            )

            p = run(self.home, str(parent))
            self.assertIn(p.returncode, (0, 3), msg=p.stderr)
            self.assertTrue((self.cursor / "plugins" / "local" / "parent-plugin").exists())
            self.assertTrue((self.cursor / "plugins" / "local" / "dep-plugin").exists())

    def test_resolve_unknown(self):
        p = run(self.home, "--resolve", "definitely-not-installed")
        self.assertEqual(p.returncode, 1)
        out = json.loads(p.stdout)
        self.assertEqual(out["kind"], "unknown")


if __name__ == "__main__":
    unittest.main()
