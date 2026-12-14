import json
import re
import unittest
from pathlib import Path

from portable import render

ROOT = Path(__file__).resolve().parents[1]


class Portability(unittest.TestCase):
    def test_english_sources(self):
        paths = [ROOT, ROOT / "kit", ROOT / "tests"]
        for folder in paths:
            for path in folder.iterdir():
                if path.is_file() and (path.suffix in (".md", ".py") or path.name == "LICENSE"):
                    self.assertNotRegex(path.read_text(encoding="utf-8"),
                                        r"[\u3400-\u9fff\uf900-\ufaff]", str(path))

    def test_json_examples(self):
        for name in ("ADAPTERS.md", "kit/RUNTIME.md", "kit/DESK.md"):
            for snippet in re.findall(r"```json\n(.*?)\n```", (ROOT / name).read_text(), re.S):
                self.assertIsInstance(json.loads(snippet), (dict, list))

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
