import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib import conflicts


class ConflictTests(unittest.TestCase):
    def test_reserved_collision_fails(self):
        with self.assertRaises(conflicts.CollisionError) as cm:
            conflicts.resolve_names(
                proposed_commands=["install"], proposed_skills=[], proposed_agents=[],
                reserved={"install"}, builtins=set(),
                taken_commands={}, taken_skills={}, taken_agents={},
                renames={}, force=False, current_plugin="p",
            )
        self.assertIn("reserved", str(cm.exception))

    def test_builtin_collision_fails(self):
        with self.assertRaises(conflicts.CollisionError) as cm:
            conflicts.resolve_names(
                proposed_commands=["debug"], proposed_skills=[], proposed_agents=[],
                reserved=set(), builtins={"debug"},
                taken_commands={}, taken_skills={}, taken_agents={},
                renames={}, force=False, current_plugin="p",
            )
        self.assertIn("Cursor built-in", str(cm.exception))

    def test_cross_plugin_collision_fails(self):
        with self.assertRaises(conflicts.CollisionError):
            conflicts.resolve_names(
                proposed_commands=["foo"], proposed_skills=[], proposed_agents=[],
                reserved=set(), builtins=set(),
                taken_commands={"foo": "other-plugin"}, taken_skills={}, taken_agents={},
                renames={}, force=False, current_plugin="me",
            )

    def test_rename_resolves(self):
        cmds, _, _ = conflicts.resolve_names(
            proposed_commands=["debug"], proposed_skills=[], proposed_agents=[],
            reserved=set(), builtins={"debug"},
            taken_commands={}, taken_skills={}, taken_agents={},
            renames={"debug": "debug-fe"}, force=False, current_plugin="me",
        )
        self.assertEqual(cmds, {"debug": "debug-fe"})

    def test_force_overrides(self):
        cmds, _, _ = conflicts.resolve_names(
            proposed_commands=["debug"], proposed_skills=[], proposed_agents=[],
            reserved=set(), builtins={"debug"},
            taken_commands={}, taken_skills={}, taken_agents={},
            renames={}, force=True, current_plugin="me",
        )
        self.assertEqual(cmds, {"debug": "debug"})

    def test_within_plugin_collision_always_fails(self):
        # Two commands renamed to the same final name → fail even with --force
        with self.assertRaises(conflicts.CollisionError):
            conflicts.resolve_names(
                proposed_commands=["a", "b"], proposed_skills=[], proposed_agents=[],
                reserved=set(), builtins=set(),
                taken_commands={}, taken_skills={}, taken_agents={},
                renames={"a": "x", "b": "x"}, force=True, current_plugin="me",
            )

    def test_parse_renames(self):
        out = conflicts.parse_renames(["foo=bar", "/baz=qux"])
        self.assertEqual(out, {"foo": "bar", "baz": "qux"})

    def test_parse_renames_invalid(self):
        with self.assertRaises(ValueError):
            conflicts.parse_renames(["no-equals"])


if __name__ == "__main__":
    unittest.main()
