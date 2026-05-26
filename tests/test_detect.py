import json
import tempfile
import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from lib import detect


FIXTURES = ROOT / "tests" / "fixtures"


class DetectTests(unittest.TestCase):
    def test_classify_single_claude(self):
        kind = detect.classify(FIXTURES / "single-claude")
        self.assertEqual(kind, detect.Kind.PLUGIN_CLAUDE)

    def test_classify_native_cursor(self):
        kind = detect.classify(FIXTURES / "native-cursor")
        self.assertEqual(kind, detect.Kind.PLUGIN_CURSOR)

    def test_classify_marketplace_claude_implicit(self):
        kind = detect.classify(FIXTURES / "marketplace-claude")
        self.assertEqual(kind, detect.Kind.MARKETPLACE_CLAUDE)

    def test_list_marketplace_plugins(self):
        plugins = detect.list_marketplace_plugins(FIXTURES / "marketplace-claude")
        names = [p[0] for p in plugins]
        self.assertIn("plugin-a", names)
        self.assertIn("plugin-b", names)
        self.assertEqual(len(plugins), 2)

    def test_manifest_name(self):
        self.assertEqual(
            detect.manifest_name(FIXTURES / "single-claude"),
            "demo-claude",
        )

    def _make_claude_market(self, plugins):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / ".claude-plugin").mkdir()
        (root / ".claude-plugin" / "marketplace.json").write_text(
            json.dumps({"name": "test-market", "plugins": plugins})
        )
        return root

    def test_source_string_dot_slash(self):
        root = self._make_claude_market([{"name": "pm", "source": "./"}])
        plugins = detect.list_marketplace_plugins(root)
        self.assertEqual(len(plugins), 1)
        self.assertEqual(plugins[0][0], "pm")
        self.assertEqual(plugins[0][1], root)

    def test_source_string_subdir(self):
        root = self._make_claude_market([{"name": "pm", "source": "./skills"}])
        plugins = detect.list_marketplace_plugins(root)
        self.assertEqual(plugins, [("pm", root / "skills")])

    def test_source_string_bare_subdir(self):
        root = self._make_claude_market([{"name": "pm", "source": "tools"}])
        plugins = detect.list_marketplace_plugins(root)
        self.assertEqual(plugins, [("pm", root / "tools")])

    def test_source_object_skipped(self):
        root = self._make_claude_market([
            {"name": "pm", "source": {"url": "https://x", "path": "x", "ref": "main"}}
        ])
        plugins = detect.list_marketplace_plugins(root)
        self.assertEqual(plugins, [])

    def test_source_missing_falls_back_to_name(self):
        root = self._make_claude_market([{"name": "pm"}])
        plugins = detect.list_marketplace_plugins(root)
        self.assertEqual(plugins, [("pm", root / "pm")])

    def test_legacy_path_field_still_works(self):
        root = self._make_claude_market([{"name": "pm", "path": "./legacy-dir"}])
        plugins = detect.list_marketplace_plugins(root)
        self.assertEqual(plugins, [("pm", root / "legacy-dir")])

    def test_source_overrides_legacy_path(self):
        root = self._make_claude_market([
            {"name": "pm", "source": "./new", "path": "./old"}
        ])
        plugins = detect.list_marketplace_plugins(root)
        self.assertEqual(plugins, [("pm", root / "new")])


if __name__ == "__main__":
    unittest.main()
