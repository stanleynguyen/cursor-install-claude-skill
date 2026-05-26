import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from lib import frontmatter as fm


class FrontmatterTests(unittest.TestCase):
    def test_split_basic(self):
        text = "---\nname: foo\ndescription: hello\n---\nbody\n"
        meta, body = fm.split(text)
        self.assertEqual(meta["name"], "foo")
        self.assertEqual(meta["description"], "hello")
        self.assertEqual(body, "body\n")

    def test_inline_list(self):
        text = '---\npaths: ["a/b", "c.d"]\n---\nbody'
        meta, _ = fm.split(text)
        self.assertEqual(meta["paths"], ["a/b", "c.d"])

    def test_bool_and_int(self):
        text = "---\ndisable-model-invocation: true\nmaxTurns: 8\n---\nbody"
        meta, _ = fm.split(text)
        self.assertIs(meta["disable-model-invocation"], True)
        self.assertEqual(meta["maxTurns"], 8)

    def test_block_list(self):
        text = "---\ntools:\n  - Read\n  - Grep\n---\nbody"
        meta, _ = fm.split(text)
        self.assertEqual(meta["tools"], ["Read", "Grep"])

    def test_no_frontmatter(self):
        meta, body = fm.split("plain body\n")
        self.assertEqual(meta, {})
        self.assertEqual(body, "plain body\n")

    def test_join_roundtrip(self):
        meta = {"name": "x", "description": "y"}
        body = "B\n"
        out = fm.join(meta, body)
        meta2, body2 = fm.split(out)
        self.assertEqual(meta2["name"], "x")
        self.assertEqual(meta2["description"], "y")
        self.assertEqual(body2, "B\n")


if __name__ == "__main__":
    unittest.main()
