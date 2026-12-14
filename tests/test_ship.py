"""A simulated GitHub service backed by real local Git objects. No accounts or network."""

import contextlib
import copy
import io
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import Mock, patch

from kit import forge, loop, run, ship


class LocalGitHub:
    def git(self, *args, stdin=None):
        env = dict(
            os.environ,
            GIT_AUTHOR_NAME="Fixture",
            GIT_AUTHOR_EMAIL="fixture@example.org",
            GIT_COMMITTER_NAME="Fixture",
            GIT_COMMITTER_EMAIL="fixture@example.org",
        )
        return subprocess.check_output(
            ["git", "--git-dir", str(self.repo), *args], input=stdin, env=env, text=True
        ).strip()

    def __init__(self, root):
        self.repo = root / "fixture.git"
        subprocess.run(
            ["git", "init", "--bare", "-q", "--initial-branch=master", str(self.repo)], check=True
        )
        empty = self.git("mktree", stdin="")
        self.base = self.git("commit-tree", empty, "-m", "Initial")
        self.git("update-ref", "refs/heads/master", self.base)
        blob = self.git("hash-object", "-w", "--stdin", stdin="Updated guide\n")
        subtree = self.git("mktree", stdin=f"100644 blob {blob}\tguide.md\n")
        self.tree = self.git("mktree", stdin=f"040000 tree {subtree}\tdocs\n")
        self.head = self.git("commit-tree", self.tree, "-p", self.base, "-m", "Improve guide")
        repo = {"id": 101, "full_name": "owner/repo"}
        self.pr = {
            "number": 7,
            "draft": False,
            "state": "open",
            "user": {"id": 201},
            "labels": [{"name": "maintainer-ready"}],
            "head": {"repo": dict(repo), "sha": self.head},
            "base": {"repo": dict(repo), "ref": "master", "sha": self.base},
            "mergeable": True,
            "mergeable_state": "clean",
            "merged": False,
            "changed_files": 1,
            "additions": 1,
            "deletions": 0,
        }
        self.checks = [
            {
                "id": 91,
                "name": "test",
                "status": "completed",
                "conclusion": "success",
                "app": {"id": 1001},
            }
        ]
        self.files = [
            {"filename": "docs/guide.md", "status": "added", "changes": 1, "patch": "+Updated guide"}
        ]
        self.review = {"id": 99, "user": {"id": 301}, "state": "APPROVED", "commit_id": self.head}
        self.reviews = [self.review]
        self.published = None
        self.tag = None
        self.writes = []
        self.lose = None
        self.protected = True
        self.user = 401
        self.additional_checks = 0

    def request(self, path, method="GET", data=None, optional=False):
        if method == "GET":
            return copy.deepcopy(self.read(path, optional))
        self.writes.append((method, path))
        if method == "PUT" and path == "/pulls/7/merge":
            if data != {"sha": self.pr["head"]["sha"], "merge_method": "merge"}:
                raise forge.Refused("head changed")
            self.merged = self.git(
                "commit-tree", self.tree, "-p", self.base, "-p", self.head, "-m", "Merge PR"
            )
            self.git("update-ref", "refs/heads/master", self.merged, self.base)
            self.pr.update(
                state="closed", merged=True, merged_by={"id": 401}, merge_commit_sha=self.merged
            )
        elif method == "POST" and path == "/git/refs":
            self.tag = data["ref"].split("/")[-1]
            self.git("update-ref", data["ref"], data["sha"], "0" * 40)
        elif method == "POST" and path == "/releases":
            if self.published is not None:
                raise AssertionError("duplicate release")
            self.published = dict(data, id=901, author={"id": 401}, published_at="2026-01-01T00:00:00Z")
        else:
            raise AssertionError((method, path))
        if self.lose == path:
            raise forge.Unavailable("lost response")
        return {}

    def read(self, path, optional):
        if path == "/user":
            return {"id": self.user}
        if path.startswith("/pulls?"):
            return [self.pr] if not self.pr["merged"] else []
        if path == "/pulls/7":
            return self.pr
        if path.startswith("/pulls/7/reviews?"):
            return self.reviews
        if path.startswith("/pulls/7/files?"):
            return self.files
        if path.startswith("/compare/"):
            return {"status": "ahead", "merge_base_commit": {"sha": self.base}}
        if path.startswith("/commits/"):
            commit = path.split("/")[2]
            rows = [dict(c, head_sha=c.get("head_sha", commit)) for c in self.checks]
            return {"total_count": len(rows) + self.additional_checks, "check_runs": rows}
        if path == "/branches/master":
            return {
                "name": "master",
                "protected": self.protected,
                "commit": {"sha": self.git("rev-parse", "master")},
            }
        if path.startswith("/git/commits/"):
            sha = path.split("/")[-1]
            parents = self.git("show", "-s", "--format=%P", sha).split()
            return {"sha": sha, "parents": [{"sha": p} for p in parents]}
        if path.startswith("/git/ref/tags/") and optional:
            if not self.tag:
                return None
            ref = "refs/tags/" + self.tag
            return {"ref": ref, "object": {"type": "commit", "sha": self.git("rev-parse", ref)}}
        if path.startswith("/releases/tags/") and optional:
            return self.published
        raise AssertionError("unexpected request " + path)


class Delivery(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "queue.sqlite"
        self.db = run.connect(self.path)
        self.addCleanup(self.db.close)
        ship.initialize(self.db)
        self.api = LocalGitHub(self.root)
        self.p = dict(ship.example(), mode="release", expires_utc="2099-01-01T00:00:00Z")

    def step(self):
        with contextlib.closing(run.connect(self.path)) as db:
            return ship.cycle(db, self.api, self.p, True, lambda: None)["stage"]

    def test_cli_default_preview_pin_and_pause(self):
        home = self.root / "project" / ".maintainer"
        home.mkdir(parents=True)
        cfg = self.root / "policy.json"
        cfg.write_text(json.dumps(self.p))

        def call(action, *args):
            with (
                patch.object(run, "HOME", home),
                patch.object(forge, "GitHub", return_value=self.api),
                patch.object(sys, "argv", ["ship.py", action, "--policy", str(cfg), *args]),
                patch.dict(os.environ, {ship.TOKEN: "synthetic"}),
                contextlib.redirect_stdout(io.StringIO()) as out,
            ):
                ship.main()
                return json.loads(out.getvalue())

        self.assertEqual(call("run")["stage"], "PREVIEW")
        digest = call("check")["policy_sha256"]
        with self.assertRaises(forge.Refused):
            call("run", "--apply", "f" * 64)
        pause = home / "local/PAUSE-delivery"
        pause.touch()
        with self.assertRaises(forge.Refused):
            call("run", "--apply", digest)
        self.assertEqual(self.api.writes, [])
        pause.unlink()
        for stage in ("MERGING", "MERGED", "TAGGING", "PUBLISHING", "DONE"):
            self.assertEqual(call("run", "--apply", digest)["stage"], stage)
        status = call("status")
        self.assertEqual(status["deliveries"][0]["release_id"], 901)
        self.assertEqual(status["last"][0]["result"]["stage"], "DONE")
        self.assertNotIn("synthetic", json.dumps(status))

    def test_git_merge_tag_release_then_idle(self):
        self.assertEqual(ship.cycle(self.db, self.api, self.p)["stage"], "PREVIEW")
        self.assertEqual(self.api.writes, [])
        self.assertIsNone(ship.active(self.db))
        self.assertEqual(
            [self.step() for _ in range(6)],
            ["MERGING", "MERGED", "TAGGING", "PUBLISHING", "DONE", "IDLE"],
        )
        row = ship.summary(self.db)[0]
        self.assertEqual(row["release_id"], 901)
        self.assertEqual(self.api.git("rev-parse", row["tag"]), row["merged"])
        self.assertEqual(self.api.git("show", "master:docs/guide.md"), "Updated guide")
        self.assertEqual(len(self.api.writes), 3)
        self.assertEqual(self.api.published["target_commitish"], row["merged"])
        self.assertEqual(self.db.execute("SELECT count(*) FROM delivery_event").fetchone()[0], 5)

    def test_merge_only_never_tags_or_publishes(self):
        self.p["mode"] = "merge"
        self.assertEqual([self.step() for _ in range(3)], ["MERGING", "DONE", "IDLE"])
        self.assertEqual(len(self.api.writes), 1)
        self.assertIsNone(self.api.tag)

    def test_nonmatching_evidence_skips_without_writes(self):
        api = self.api
        for obj, key, value in [
            (api.pr, "draft", True),
            (api.pr, "mergeable", None),
            (api.pr, "labels", []),
            (api.pr["head"]["repo"], "id", 202),
            (api.pr["user"], "id", 999),
            (api.pr, "changed_files", 2),
            (api.pr, "additions", 151),
            (api.files[0], "filename", "docs/../build"),
            (api.files[0], "filename", ".github/workflows/ci"),
            (api.files[0], "filename", "docs/AGENTS.md"),
            (api.files[0], "status", "renamed"),
            (api.files[0], "patch", ""),
            (api.review, "commit_id", "0" * 40),
            (api.review, "user", {"id": 201}),
            (api.review, "state", "CHANGES_REQUESTED"),
            (api.checks[0], "status", "in_progress"),
            (api.checks[0], "head_sha", "a" * 40),
            (api.checks[0], "app", {"id": 11}),
            (api.checks[0], "conclusion", "cancelled"),
        ]:
            with self.subTest(key=key, value=value), patch.dict(obj, {key: value}):
                result = ship.cycle(self.db, api, self.p, True, lambda: None, 7)
                self.assertEqual(result["stage"], "SKIP")
        api.additional_checks = 1
        self.assertEqual(self.step(), "SKIP")
        api.additional_checks = 0
        api.protected = False
        self.assertEqual(self.step(), "IDLE")
        self.assertEqual(self.step(), "SKIP")
        self.assertFalse(api.writes)

    def test_later_review_blocks_prior_approval(self):
        self.api.reviews.append(dict(self.api.review, state="DISMISSED"))
        self.assertEqual(self.step(), "SKIP")
        self.assertFalse(self.api.writes)

    def test_pull_moves_during_review(self):
        read = self.api.read

        def change(path, optional):
            if path.startswith("/pulls/7/reviews"):
                self.api.pr["head"]["sha"] = "a" * 40
            return read(path, optional)

        with patch.object(self.api, "read", side_effect=change):
            self.assertEqual(self.step(), "SKIP")
        self.assertFalse(self.api.writes)

    def test_lost_responses_resume_without_replay(self):
        for action, expected in [
            ("/pulls/7/merge", "MERGING"),
            ("/git/refs", "TAGGING"),
            ("/releases", "PUBLISHING"),
        ]:
            self.api.lose = action
            with self.assertRaises(forge.Unavailable):
                self.step()
            self.assertEqual(self.step(), "BACKOFF")
            self.assertEqual(ship.active(self.db)["state"], expected)
            with self.db:
                self.db.execute("UPDATE delivery_scan SET retry_at=0")
            if expected == "MERGING":
                self.assertEqual(self.step(), "MERGED")
        self.assertEqual(self.step(), "DONE")
        self.assertEqual(len(self.api.writes), 3)

    def test_crash_before_write_does_not_guess(self):
        original = self.api.request

        def crash(path, method="GET", *args, **kwargs):
            if method == "PUT":
                raise KeyboardInterrupt
            return original(path, method, *args, **kwargs)

        with patch.object(self.api, "request", side_effect=crash), self.assertRaises(KeyboardInterrupt):
            self.step()
        self.assertEqual(self.step(), "WAIT")
        with patch.object(time, "time", return_value=time.time() + 3601):
            self.assertEqual(self.step(), "HOLD")
        self.assertEqual(self.step(), "HOLD")
        self.assertFalse(self.api.writes)

    def test_post_merge_ci_and_tag_collision(self):
        self.assertEqual(self.step(), "MERGING")
        self.assertEqual(self.step(), "MERGED")
        self.api.checks[0]["conclusion"] = "failure"
        self.assertEqual(self.step(), "WAIT")
        self.api.checks[0]["conclusion"] = "success"
        self.api.tag = ship.active(self.db)["tag"]
        self.api.git("update-ref", "refs/tags/" + self.api.tag, self.api.base)
        self.assertEqual(self.step(), "HOLD")
        self.assertEqual(len(self.api.writes), 1)

    def test_tag_retarget_never_publishes(self):
        for _ in range(3):
            self.step()
        self.api.git("update-ref", "refs/tags/" + self.api.tag, self.api.head)
        self.assertEqual(self.step(), "HOLD")
        self.assertIsNone(self.api.published)

    def test_wait_for_asset_receipt_without_republishing(self):
        self.p["expected_assets"] = ["app.zip"]
        for _ in range(4):
            self.step()
        self.api.published["assets"] = []
        self.assertEqual(self.step(), "WAIT")
        self.api.published["assets"] = [
            {"name": "app.zip", "state": "uploaded", "size": 29, "digest": "sha256:" + "b" * 64}
        ]
        self.assertEqual(self.step(), "DONE")
        self.assertEqual(ship.summary(self.db)[0]["evidence"]["assets"]["app.zip"]["bytes"], 29)
        self.assertEqual(len(self.api.writes), 3)

    def test_bad_asset_never_finishes(self):
        self.p["expected_assets"] = ["app.zip"]
        for _ in range(4):
            self.step()
        self.api.published["assets"] = [{"name": "app.zip", "state": "uploaded", "size": 0}]
        self.assertEqual(self.step(), "HOLD")

    def test_no_false_success_with_foreign_receipt(self):
        for _ in range(4):
            self.step()
        self.api.published["body"] = "foreign"
        self.assertEqual(self.step(), "HOLD")
        self.assertIsNone(ship.summary(self.db)[0]["release_id"])

    def test_policy_pin_and_publisher(self):
        self.api.user = 2
        with self.assertRaisesRegex(forge.Refused, "identity"):
            self.step()
        self.api.user = 401
        self.step()
        self.p["max_lines"] = 140
        with self.assertRaisesRegex(forge.Refused, "original policy"):
            self.step()
        self.assertEqual(len(self.api.writes), 1)

    def test_pause_between_review_and_write(self):
        gate = Mock(side_effect=[None, forge.Refused("paused")])
        with self.assertRaisesRegex(forge.Refused, "paused"):
            ship.cycle(self.db, self.api, self.p, True, gate)
        self.assertFalse(self.api.writes)
        self.assertIsNone(ship.active(self.db))

    def test_merge_parent_mismatch_stops_release(self):
        self.step()
        self.api.pr["merge_commit_sha"] = self.api.head
        self.assertEqual(self.step(), "HOLD")
        self.assertEqual(len(self.api.writes), 1)

    def test_rolling_budget_across_restarts(self):
        self.p["max_per_day"] = 1
        self.step()
        row = ship.active(self.db)
        ship.transition(self.db, row, "RETIRED", "local reconciliation")
        evidence = dict(json.loads(row["evidence"]), number=8)
        with self.assertRaisesRegex(forge.Refused, "24-hour"):
            ship.reserve(self.db, self.p, evidence, "new-tag")


class Transport(unittest.TestCase):
    def test_rate_limit_and_redaction(self):
        api = forge.GitHub("owner/repo", "dummy")
        api.client = Mock()
        api.client.open.side_effect = urllib.error.HTTPError(
            "https://example.invalid", 429, "sensitive", {"Retry-After": "320"}, io.BytesIO()
        )
        with self.assertRaises(forge.Unavailable) as caught:
            api.request("/pulls/1")
        self.assertEqual(caught.exception.delay, 320)
        self.assertNotIn("sensitive", str(caught.exception))

    def test_confirmation_and_expiry(self):
        self.assertLess(ship.expiry(ship.example()), time.time())
        for change in [
            {"paths": ["../"]},
            {"checks": {}},
            {"reviewer_ids": []},
            {"mode": "anything"},
            {"max_lines": True},
            {"base": "../foo"},
            {"repository": "owner/../repo"},
        ]:
            with self.assertRaises(forge.Refused):
                ship.validate(dict(ship.example(), **change))

    def test_models_do_not_inherit_publisher_token(self):
        with patch.dict(os.environ, {ship.TOKEN: "fake"}):
            cmd = [sys.executable, "-c", "import os;assert 'MAINTAINER_GITHUB_TOKEN' not in os.environ"]
            code, _, _ = loop.invoke(cmd, os.getcwd(), 5)
            self.assertEqual(code, 0)
