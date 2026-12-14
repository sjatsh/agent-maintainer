import re
import unittest
from pathlib import Path

from portable import render

ROOT = Path(__file__).resolve().parents[1]


class Portability(unittest.TestCase):
    def test_single_source(self):
        text = (ROOT / "PORTABLE.md").read_text(encoding="utf-8")
        self.assertEqual(render(), text)
        for title in ("PROJECT.md", "FLOW.md", "CARD.md", "LOOPS.md"):
            self.assertIn("## " + title, text)

    def test_links(self):
        for p in list(ROOT.glob("*.md")) + list((ROOT / "kit").glob("*.md")):
            for link in re.findall(r"\]\(([^)]+)\)", p.read_text(encoding="utf-8")):
                if not link.startswith(("https://", "#")):
                    self.assertTrue((p.parent / link.split("#")[0]).is_file(), (p, link))
