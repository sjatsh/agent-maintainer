import concurrent.futures
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from kit import run
from install import install


class Workflow(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.p = Path(t.name)
        self.path = self.p / "queue.sqlite"

    def connect(self):
        db = run.connect(self.path)
        self.addCleanup(db.close)
        return db

    def test_preview_and_preserve(self):
        p = self.p / "CLAUDE.md"
        p.write_bytes(b"local rules\r\n")
        install(self.p, ["auto"], False)
        self.assertEqual(list(self.p.iterdir()), [p])
        install(self.p, ["auto"], True)
        updated = p.read_bytes()
        self.assertTrue(updated.startswith(b"local rules\r\n"))
        self.assertNotIn(b"\n", updated.replace(b"\r\n", b""))
        self.assertTrue((self.p / "AGENTS.md").is_file())
        config = self.p / ".maintainer/PROJECT.md"
        config.write_text(config.read_text() + "local settings")
        install(self.p, ["auto"], True)
        self.assertEqual(p.read_bytes(), updated)
        self.assertTrue(config.read_text().endswith("local settings"))

    def test_preflight_conflict(self):
        (self.p / "AGENTS.md").write_text("<!-- agent-maintainer:start -->")
        with self.assertRaises(ValueError):
            install(self.p, ["all"], True)
        self.assertFalse((self.p / ".maintainer").exists())

    def test_kit_conflict(self):
        install(self.p, ["manual"], True)
        p = self.p / ".maintainer/FLOW.md"
        p.write_text("my own workflow")
        with self.assertRaises(ValueError):
            install(self.p, ["all"], True)
        self.assertEqual(p.read_text(), "my own workflow")
        self.assertFalse((self.p / "AGENTS.md").exists())

    def test_symlink(self):
        target = self.p / "outside"
        target.mkdir()
        try:
            (self.p / ".github").symlink_to(target, target_is_directory=True)
        except OSError:
            self.skipTest("host lacks symlink permission")
        with self.assertRaises(ValueError):
            install(self.p, ["all"], True)
        self.assertFalse(list(target.iterdir()))

    def test_installed_cli(self):
        install(self.p, ["all"], True)
        for name in ["AGENTS.md", "CLAUDE.md", "GEMINI.md", ".github/copilot-instructions.md"]:
            self.assertIn(".maintainer/FLOW.md", (self.p / name).read_text())
        cli = [sys.executable, str(self.p / ".maintainer/run.py")]
        def call(*args):
            return subprocess.check_output(cli + list(args), cwd=self.p, encoding="utf-8")
        self.assertEqual(json.loads(call("doctor"))["project_tests"], "NOT_RUN")
        self.assertTrue(json.loads(call("demo").splitlines()[-1])["proposal"])
        self.assertFalse((self.p / ".maintainer/local").exists())
        for k in run.PROMPTS:
            self.assertIn("UNKNOWN", call("prompt", k))
        call("add", "id1", "report")
        call("move", "id1", "1", "READY", "lead", "scoped")
        self.assertEqual(json.loads(call("show", "id1"))["events"][0]["state"], "READY")

    def test_dedup(self):
        db = self.connect()
        self.assertEqual(run.add(db, "a", "one"), run.add(db, "a", "one"))
        with self.assertRaises(ValueError):
            run.add(db, "a", "two")

    def test_two_writers(self):
        db = self.connect()
        run.add(db, "b", "feedback")
        run.move(db, "b", 1, "READY", "lead", "ok")
        def claim(actor):
            conn = run.connect(self.path)
            try:
                run.move(conn, "b", 2, "ACTIVE", actor, "claim")
                return True
            except ValueError:
                return False
            finally:
                conn.close()
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(pool.map(claim, ["a", "b"])), 1)

    def test_review(self):
        db = self.connect()
        run.add(db, "c", "report")
        def move(*args):
            return run.move(db, "c", *args)
        with self.assertRaises(ValueError):
            move(1, "ACCEPTED", "x", "skip")
        move(1, "READY", "lead", "ok")
        move(2, "ACTIVE", "a", "claim")
        with self.assertRaises(ValueError):
            move(3, "REVIEW", "b", "review", "v1")
        with self.assertRaises(ValueError):
            move(3, "REVIEW", "a", "", "v1")
        move(3, "REVIEW", "a", "tests", "v1")
        for actor, version in [("a", "v1"), ("peer", "v2")]:
            with self.assertRaises(ValueError):
                move(4, "ACCEPTED", actor, "ok", version)
        move(4, "ACCEPTED", "peer", "checked", "v1")
        with self.assertRaises(ValueError):
            move(5, "CLOSED", "lead", "changed", "v2")
        self.assertEqual(move(5, "ACTIVE", "peer", "changed")["candidate"], "")

    def test_lessons(self):
        db = self.connect()
        for day, proposal in [(1, False), (1, False), (2, False), (3, True)]:
            r = run.lesson(db, "case", f"2026-01-{day:02}", "card")
            self.assertEqual(r["proposal"], proposal)
        self.assertEqual(len(r["records"]), 3)

    def test_prompts(self):
        for kind, expected in zip(run.PROMPTS, ["20 new", "atomically", "original request", "previous review"]):
            self.assertIn(expected, run.prompt(kind))
