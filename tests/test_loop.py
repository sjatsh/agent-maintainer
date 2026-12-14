import contextlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from install import install
from kit import loop, run

REPORT = dict(number=5, updated_at="2026-01-01T00:00:00Z", title="Support bulk import",
              body="Please add this feature.")


class Runtime(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.db = run.connect(self.root / "test.sqlite")
        self.addCleanup(self.db.close)
        self.db.executescript(loop.SCHEMA)
        (self.root / "a.txt").write_text("before\n")
        self.job = dict(id="case", ready_rev=2, files=["a.txt"], edit=["a.txt"],
                        baseline=loop.digest(loop.encode({"a.txt": "before\n"})),
                        check=[sys.executable, "-c",
                               "assert open('a.txt').read() == 'after\\n', 'wrong content'"],
                        worker=["test-worker"], reviewer=["test-reviewer"],
                        expected_failure="wrong content", lesson_key="content-mismatch")
        run.add(self.db, "case", "Fix content")
        run.move(self.db, "case", 1, "READY", "lead", "verified")
        self.adapter = patch.object(loop, "ask", side_effect=self.reply).start()
        self.addCleanup(patch.stopall)

    @staticmethod
    def reply(cmd, stage, data, timeout):
        return {"work": dict(path="a.txt", old="before", new="after", reason="correction"),
                "review": dict(verdict="pass", reason="read the patch"),
                "retro": dict(cause="agent-label", reason="verify new output"),
                "intake": dict(kind="feature", reason="enhancement")}[stage]

    def step(self):
        return loop.step(self.db, self.root, {"job": self.job}, 5)

    def test_verified_turns_and_resume(self):
        sha = self.step()["candidate"]
        self.assertEqual(self.step()["stage"], "awaiting-approval")
        self.job["approve"] = sha
        for stage in ["verify", "review", "retro", "idle", "idle"]:
            with contextlib.closing(run.connect(self.root / "test.sqlite")) as db:
                result = loop.step(db, self.root, {"job": self.job}, 5)
                self.assertEqual(result["stage"], stage)
        self.assertEqual(self.adapter.call_count, 3)
        self.assertEqual(self.db.execute("SELECT state FROM card").fetchone()[0], "REVIEW")
        self.assertEqual(self.db.execute("SELECT cause FROM lesson").fetchone()[0], "content-mismatch")
        self.assertEqual((self.root / "a.txt").read_text(), "before\n")
        self.assertEqual(len(loop.show(self.db, "case")), 4)

    def test_two_scans_one_alert(self):
        plan = dict(self.job, summary="test case")
        a = loop.watch(self.db, self.root, plan, 5)
        b = loop.watch(self.db, self.root, plan, 5)
        self.assertTrue(a["new"])
        self.assertFalse(b["new"])
        self.assertEqual(a["id"], b["id"])
        self.assertEqual(loop.show(self.db, a["id"])[0]["result"]["exit"], 1)
        self.adapter.assert_not_called()

    def test_waiting_job_yields(self):
        run.add(self.db, "second", "another report")
        run.move(self.db, "second", 1, "READY", "lead", "authorized")
        second = dict(self.job, id="second")
        cfg = {"jobs": [self.job, second]}
        def tick():
            return loop.dispatch(self.db, self.root, cfg, 5)
        self.assertEqual(tick()["id"], "case")
        second["approve"] = tick()["candidate"]
        self.assertEqual(tick()["stage"], "verify")
        self.assertEqual(tick()["stage"], "review")
        self.assertEqual(tick()["stage"], "retro")
        self.assertEqual(tick()["waiting"][0]["id"], "case")

    def test_single_waiting_job_allows_classification(self):
        cfg = {"job": self.job, "github": "o/r", "classifier": ["model"],
               "classification_limit": 2}
        proposal = loop.dispatch(self.db, self.root, cfg, 5)
        self.assertEqual(loop.dispatch(self.db, self.root, cfg, 5)["stage"], "awaiting-approval")
        loop.intake(self.db, "o/r", lambda *_: ([REPORT], False))
        result = loop.dispatch(self.db, self.root, cfg, 5)
        self.assertEqual(result["stage"], "intake")
        self.assertEqual(result["waiting"][0]["candidate"], proposal["candidate"])
        self.assertEqual(loop.status(self.db)["unverified"],
                         [dict(id="case", candidate=proposal["candidate"])])
        self.assertEqual(self.adapter.call_count, 2)
        self.assertEqual([r["stage"] for r in loop.show(self.db, "case")], ["work"])

    def test_no_blanket_approval(self):
        self.job["approve"] = "a" * 64
        with self.assertRaisesRegex(ValueError, "inspect a proposal"):
            self.step()
        self.assertEqual(loop.status(self.db)["cards"], {"READY": 1})
        self.adapter.assert_not_called()

    def test_status_distinguishes_success_from_failure(self):
        self.assertIsNone(loop.status(self.db)["heartbeat"])
        with patch.object(loop.time, "time", side_effect=[101, 200, 203]):
            loop.heartbeat(self.db, "idle", completed=True)
            loop.heartbeat(self.db, "running")
            loop.heartbeat(self.db, "stopped", "ValueError")
        self.assertEqual(loop.status(self.db)["heartbeat"],
                         dict(updated=203, last_success=101, stage="stopped", detail="ValueError"))
        for day in (1, 2, 3, 3):
            run.lesson(self.db, "arithmetic", f"2026-01-0{day}", "case")
        self.assertEqual(loop.status(self.db)["rule_proposals"], [dict(cause="arithmetic", days=3)])

    def test_foreign_repo_never_enters_classifier(self):
        loop.intake(self.db, "other/repo", lambda *_: ([REPORT], False), True)
        cfg = {"github": "o/r", "classifier": ["model"]}
        self.assertEqual(loop.step(self.db, self.root, cfg, 5)["stage"], "idle")
        self.adapter.assert_not_called()
        loop.intake(self.db, "o/r", lambda *_: ([REPORT], False), True)
        self.assertEqual(loop.step(self.db, self.root, dict(cfg, include_body=True), 5)["kind"], "feature")
        self.assertEqual(self.adapter.call_args.args[2]["body"], REPORT["body"])

    def test_no_automatic_approval(self):
        self.step()
        self.job["approve"] = "other"
        with self.assertRaisesRegex(ValueError, "wrong approved"):
            self.step()
        self.assertEqual(len(loop.show(self.db, "case")), 1)

    def test_changed_source(self):
        self.job["approve"] = self.step()["candidate"]
        (self.root / "a.txt").write_text("user edit\n")
        with self.assertRaisesRegex(ValueError, "baseline changed"):
            self.step()

    def test_changed_check(self):
        self.job["approve"] = self.step()["candidate"]
        self.job["check"] = ["changed"]
        with self.assertRaisesRegex(ValueError, "job changed"):
            self.step()

    def test_failed_check_stops_replay(self):
        self.job["extra_checks"] = [[sys.executable, "-c", "exit(1)"]]
        self.job["approve"] = self.step()["candidate"]
        with self.assertRaisesRegex(ValueError, "additional check failed"):
            self.step()
        with self.assertRaisesRegex(ValueError, "interrupted"):
            self.step()
        self.assertEqual(loop.show(self.db, "case")[-1]["status"], "STOPPED")
        self.assertEqual(self.adapter.call_count, 1)

    def test_retry_only_failed_retro(self):
        self.job["approve"] = self.step()["candidate"]
        self.step()
        self.step()
        self.adapter.side_effect = subprocess.TimeoutExpired(["model"], 1)
        with self.assertRaises(subprocess.TimeoutExpired):
            self.step()
        with self.assertRaisesRegex(ValueError, "interrupted"):
            self.step()
        def retry(job, stage):
            return loop.step(self.db, self.root, {"job": job}, 5, stage)
        with self.assertRaisesRegex(ValueError, "stopped"):
            retry(self.job, "review")
        with self.assertRaisesRegex(ValueError, "job changed"):
            retry(dict(self.job, reviewer=["changed"]), "retro")
        self.adapter.side_effect = self.reply
        with patch.object(loop, "test_copy", side_effect=AssertionError("reran tests")):
            self.assertEqual(retry(self.job, "retro")["stage"], "retro-retry")
            self.assertEqual(self.step()["stage"], "idle")
        self.assertEqual(loop.status(self.db)["incomplete"], [])
        self.assertEqual([t["status"] for t in loop.show(self.db, "case")],
                         ["DONE", "DONE", "DONE", "STOPPED", "DONE"])
        self.assertEqual(self.db.execute("SELECT count(*) FROM lesson").fetchone()[0], 1)
        with self.assertRaisesRegex(ValueError, "stopped"):
            retry(self.job, "retro")
        self.assertEqual(self.adapter.call_count, 4)

    def test_failed_retry_stays_stopped(self):
        self.job["approve"] = self.step()["candidate"]
        self.step()
        self.adapter.side_effect = ValueError("no model")
        with self.assertRaisesRegex(ValueError, "no model"):
            self.step()
        for message in ("no model", "stopped"):
            with self.assertRaisesRegex(ValueError, message):
                loop.step(self.db, self.root, {"job": self.job}, 5, "review")
        self.assertEqual(loop.status(self.db)["incomplete"][0]["stage"], "review-retry")
        with self.assertRaisesRegex(ValueError, "interrupted"):
            self.step()
        self.assertEqual(self.adapter.call_count, 3)

    def test_retry_refuses_unresolved_running_turn(self):
        self.job["approve"] = self.step()["candidate"]
        self.step()
        self.adapter.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.step()
        with self.assertRaisesRegex(ValueError, "stopped"):
            loop.step(self.db, self.root, {"job": self.job}, 5, "review")
        self.assertEqual(self.adapter.call_count, 2)

    def test_no_edit_on_wrong_failure(self):
        self.job["expected_failure"] = "different symptom"
        with self.assertRaisesRegex(ValueError, "did not reproduce"):
            self.step()
        self.adapter.assert_not_called()

    def test_no_escape(self):
        for name in ["../x", "/tmp/x", ".git/config", ".maintainer/run.py", "x/../../test"]:
            with self.assertRaises(ValueError):
                loop.safe_path(self.root, name)
        self.adapter.side_effect = None
        self.adapter.return_value = dict(path="../x", old="before", new="after")
        with self.assertRaisesRegex(ValueError, "out-of-scope"):
            self.step()

    def test_interrupted_worker(self):
        self.adapter.side_effect = KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            self.step()
        self.assertEqual(loop.show(self.db, "case")[0]["status"], "RUNNING")
        self.assertEqual(loop.status(self.db)["incomplete"][0]["stage"], "work")
        with self.assertRaisesRegex(ValueError, "interrupted"):
            self.step()
        self.assertEqual(self.adapter.call_count, 1)

    def test_one_writer(self):
        with loop.exclusive(self.root):
            with self.assertRaises(sqlite3.OperationalError):
                with loop.exclusive(self.root):
                    self.fail("second runner acquired lock")
        with loop.exclusive(self.root):
            pass

    def test_transactional_scan(self):
        def feed(items, more=False):
            return loop.intake(self.db, "org/project", lambda repo, page: (items, more))
        with self.assertRaises(KeyError):
            feed([REPORT, {}], True)
        self.assertEqual(self.db.execute("SELECT count(*) FROM card").fetchone()[0], 1)
        self.assertEqual(feed([REPORT], True)["next_page"], 2)
        self.assertEqual(feed([REPORT])["added"], [])
        self.assertEqual(feed([REPORT])["page"], 1)
        changed = dict(REPORT, title="Different title")
        self.assertEqual(len(feed([changed])["added"]), 1)
        other = dict(REPORT, pull_request={})
        self.assertIn(":pr:", feed([other])["added"][0])

    def test_intake_is_advisory_and_limited(self):
        cfg = {"github": "o/r", "classifier": ["model"], "classification_limit": 1}
        run.add(self.db, "private", "Do not forward this local item")
        loop.intake(self.db, "o/r", lambda *_: ([REPORT, dict(REPORT, number=6)], False))
        result = loop.step(self.db, self.root, cfg, 5)
        self.assertEqual(result["kind"], "feature")
        self.assertEqual(self.adapter.call_args.args[2]["body"], "")
        self.assertEqual(loop.step(self.db, self.root, cfg, 5)["stage"],
                         "classification-budget-exhausted")
        self.assertEqual(self.adapter.call_count, 1)
        self.assertEqual(self.db.execute("SELECT state FROM card WHERE id=?",
                                         (result["id"],)).fetchone()[0], "INBOX")

    def test_process_timeout(self):
        with self.assertRaises(subprocess.TimeoutExpired):
            loop.invoke([sys.executable, "-c", "import time; time.sleep(10)"], self.root, 0.2)

    def test_adapter_contract(self):
        patch.stopall()
        cmd = [sys.executable, "-c",
               "import json,sys; assert 'DATA:' in sys.stdin.read(); "
               "print(json.dumps(dict(kind='feature',reason='new')))"]
        self.assertEqual(loop.ask(cmd, "intake", {}, 5)["kind"], "feature")
        with self.assertRaises(ValueError):
            loop.ask(cmd, "review", {}, 5)
        with self.assertRaises(ValueError):
            loop.ask([sys.executable, "-c", "print('bad')"], "work", {}, 5)

    def test_retro_does_not_accept_example_key(self):
        patch.stopall()
        cmd = [sys.executable, "-c",
               "import json,sys; assert 'stable-short-key' not in sys.stdin.read(); "
               "print(json.dumps(dict(cause=sys.argv[1],reason='test both operand orders')))"]
        with self.assertRaisesRegex(ValueError, "invalid cause"):
            loop.ask(cmd+["stable-short-key"], "retro", {}, 5)
        result = loop.ask(cmd+["lost-overflow-carry"], "retro", {}, 5)
        self.assertEqual(result["cause"], "lost-overflow-carry")
        for day in (1, 2, 3):
            run.lesson(self.db, "stable-short-key", f"2026-01-0{day}", "legacy record")
        self.assertEqual(loop.status(self.db)["rule_proposals"], [])

    def test_review_retry_allows_retro(self):
        self.job["approve"] = self.step()["candidate"]
        self.step()
        self.adapter.side_effect = ValueError("invalid reply")
        with self.assertRaisesRegex(ValueError, "invalid reply"):
            self.step()
        self.adapter.side_effect = self.reply
        result = loop.step(self.db, self.root, {"job": self.job}, 5, "review")
        self.assertEqual(result["stage"], "review-retry")
        self.assertEqual(self.step()["stage"], "retro")
        self.assertEqual(self.step()["stage"], "idle")
        self.assertFalse(loop.status(self.db)["incomplete"])

    def test_installed_cli(self):
        target = self.root / "project"
        target.mkdir()
        install(target, ["manual"], True)
        (target / "a.txt").write_text("before\n")
        cmd = [sys.executable, str(target / ".maintainer/loop.py")]
        plan = self.root / "plan.json"
        plan.write_text(json.dumps({"watch": dict(self.job, summary="demo")}))
        args = cmd + ["--plan", str(plan)]
        first = json.loads(subprocess.check_output(args))
        alert = first["source"]["watch"]
        self.assertTrue(alert["new"])
        self.assertFalse(json.loads(subprocess.check_output(args))["source"]["watch"]["new"])
        with loop.exclusive(target / ".maintainer/local", "sources"):
            duplicate = subprocess.run(args, capture_output=True, timeout=5)
            self.assertNotEqual(duplicate.returncode, 0)
            self.assertIn(b"locked", duplicate.stderr)
        with loop.exclusive(target / ".maintainer/local"):
            # A job claim leaves source collection available.
            self.assertFalse(json.loads(subprocess.check_output(args))["source"]["watch"]["new"])
            self.assertEqual(len(json.loads(subprocess.check_output(cmd+["--show", alert["id"]]))), 1)
            status = json.loads(subprocess.check_output(cmd+["--status"]))
            self.assertEqual(status["cards"], {"INBOX": 1})
            self.assertEqual(status["heartbeat"]["detail"], "FAIL")
        plan.write_text(json.dumps({"github": "org/repo", "classifier": ["model"]}))
        for cycles in ("0", "1"):
            denied = subprocess.run(args+["--cycles", cycles], capture_output=True, timeout=5)
            self.assertIn(b"classification_limit", denied.stderr)
