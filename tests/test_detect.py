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


if __name__ == "__main__":
    unittest.main()
