import contextlib
import io
import json
import os
import plistlib
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from install import install
from kit import channels, coordination, desk, keeper, loop, run, ship


class Keeper(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "state.sqlite"
        self.db = run.connect(self.path)
        self.addCleanup(self.db.close)
        self.db.executescript(keeper.SCHEMA)
        self.now = 1000

    def tick(self, ok, db=None):
        return keeper.tick(
            db or self.db,
            "sources",
            lambda: (ok, "OK" if ok else "ERROR"),
            10,
            50,
            lambda: self.now,
            lambda *_: 0,
        )

    def test_persistent_backoff_and_recovery(self):
        for retry in (20, 40, 80, 160, 900):
            self.assertEqual(self.tick(False), retry)
            self.now += 1
            with contextlib.closing(run.connect(self.path)) as restored:
                self.assertEqual(self.tick(True, restored), retry - 1)
            self.now += retry - 1
        row = keeper.statuses(self.db, self.now)[0]
        self.assertEqual((row["attempts"], row["state"], row["failures"]), (5, "COOLDOWN", 5))
        self.assertTrue(keeper.statuses(self.db, self.now + 31)[0]["stale"])
        self.assertEqual(self.tick(True), 10)
        row = keeper.statuses(self.db, self.now)[0]
        self.assertEqual((row["attempts"], row["last_ok"], row["failures"]), (6, self.now, 0))

    def test_interrupted_supervisor_retains_reservation(self):
        with self.assertRaises(KeyboardInterrupt):
            keeper.tick(
                self.db, "sources", Mock(side_effect=KeyboardInterrupt), 10, 60, lambda: self.now
            )
        self.assertEqual(self.tick(True), 20)
        row = keeper.statuses(self.db, self.now)[0]
        self.assertEqual((row["attempts"], row["result"]), (1, "INTERRUPTED"))
        self.now += 20
        self.assertEqual(self.tick(True), 10)

    def test_thirty_simulated_days_bounded_history(self):
        with contextlib.closing(run.connect(":memory:")) as db:
            db.executescript(keeper.SCHEMA)
            start = self.now
            attempts = 0
            while self.now - start < 30 * 86400:
                attempts += 1
                ok = attempts % 97 != 0
                self.now += keeper.tick(
                    db, "jobs", lambda ok=ok: (ok, "sample"), 300, 900, lambda: self.now, lambda *_: 0
                )
            rows = keeper.statuses(db, self.now)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["attempts"], attempts)
            self.assertGreater(attempts, 8000)
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")

    def test_real_watchdog_and_credential_isolation(self):
        with patch.dict(os.environ, {ship.TOKEN: "synthetic"}):
            script = "import os;assert 'MAINTAINER_GITHUB_TOKEN' not in os.environ"
            self.assertEqual(keeper.execute([sys.executable, "-c", script], 5, False), (True, "OK"))
        cmd = [sys.executable, "-c", "import time;time.sleep(20)"]
        self.assertEqual(keeper.execute(cmd, 0.2, False), (False, "TIMEOUT"))

    def test_project_cli_restarts_not_counting_sleep(self):
        target = self.root / "project"
        target.mkdir()
        with contextlib.redirect_stdout(io.StringIO()):
            install(target, ["manual"], True)
        local = target / ".maintainer/local"
        plan = self.root / "desk.json"
        plan.write_text(json.dumps(desk.example()))
        script = [sys.executable, str(target / ".maintainer/keeper.py")]
        check = script + ["status", "--lane", "analysis", "--check"]
        cmd = script + [
            "run",
            "--lane",
            "analysis",
            "--interval",
            "1",
            "--plan",
            str(plan),
            "--ticks",
            "1",
        ]
        self.assertEqual(subprocess.run(check, capture_output=True, check=False).returncode, 2)
        for n in (1, 2):
            row = json.loads(subprocess.check_output(cmd, timeout=6))
            self.assertEqual(row["attempts"], n)
        self.assertEqual(json.loads(subprocess.check_output(check))[0]["failures"], 0)
        (local / "PAUSE-analysis").touch()
        self.assertEqual(json.loads(subprocess.check_output(cmd))["stage"], "PAUSED")
        self.assertEqual(subprocess.run(check, capture_output=True, check=False).returncode, 2)
        with loop.exclusive(local, "keeper-analysis"):
            self.assertNotEqual(subprocess.run(cmd, capture_output=True, check=False).returncode, 0)

    def test_units_pin_plan_without_secrets(self):
        plan = self.root / "my % plan.json"
        token = self.root / "credential"
        token.write_text("dummy value")
        args = ("delivery", plan, 60, 120, "a" * 64, token)
        plist = keeper.service_unit("launchd", *args)
        unit = keeper.service_unit("systemd", *args)
        self.assertTrue(plistlib.loads(plist.encode())["KeepAlive"])
        self.assertIn(str(plan), plistlib.loads(plist.encode())["ProgramArguments"])
        self.assertIn("my %% plan", unit)
        self.assertIn("Restart=always", unit)
        self.assertNotIn("dummy value", plist + unit)
        with self.assertRaises(ValueError):
            keeper.command("jobs", plan, "a" * 64)

    def test_health_command_includes_keeper_and_delivery(self):
        self.tick(True)
        db = coordination.initialize(self.path)
        self.addCleanup(db.close)
        ship.initialize(db)
        ship.reserve(db, ship.example(), {"number": 7, "head": "a" * 40, "base": "b" * 40}, "")
        result = coordination.receive(
            db, desk.example(), channels.Event("telegram", "1", "123", "123", "/health")
        )
        self.assertIn("Keeper sources", result.text)
        self.assertIn("Delivery PR #7 MERGING", result.text)

    @unittest.skipUnless(os.name == "posix", "POSIX file modes")
    def test_private_token_file(self):
        path = self.root / "credential"
        path.write_text("dummy")
        path.chmod(0o644)
        with self.assertRaises(ValueError):
            ship.credential(path)
        path.chmod(0o600)
        self.assertEqual(ship.credential(path), "dummy")
        link = self.root / "alias"
        link.symlink_to(path)
        with self.assertRaises(ValueError):
            ship.credential(link)
