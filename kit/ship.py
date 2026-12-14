"""One read-only inspection or one authorized GitHub delivery step per invocation."""

import argparse
import contextlib
import datetime
import json
import os
import re
import secrets
import sqlite3
import stat
import sys
import time
from pathlib import Path

if __package__:
    from . import forge, loop, run
    from .forge import Refused, Unavailable, require
else:
    import forge
    import loop
    import run
    from forge import Refused, Unavailable, require

SCHEMA = """
CREATE TABLE IF NOT EXISTS delivery (
 repo TEXT, pr INTEGER, head TEXT, base TEXT, policy TEXT, tag TEXT, marker TEXT,
 state TEXT, started INTEGER, updated INTEGER, merged TEXT, release_id INTEGER,
 evidence TEXT, detail TEXT, PRIMARY KEY(repo, pr)
);
CREATE TABLE IF NOT EXISTS delivery_scan (
 repo TEXT PRIMARY KEY, page INTEGER, after_pr INTEGER, retry_at INTEGER
);
CREATE TABLE IF NOT EXISTS delivery_last (
 slot INTEGER PRIMARY KEY, at INTEGER, result TEXT
);
CREATE TABLE IF NOT EXISTS delivery_event (
 repo TEXT, pr INTEGER, state TEXT, at INTEGER, detail TEXT
);
"""
TOKEN = "MAINTAINER_GITHUB_TOKEN"


def example():
    return {
        "repository": "OWNER/REPO",
        "repository_id": 101,
        "base": "master",
        "mode": "merge",
        "label": "maintainer-ready",
        "author_ids": [201],
        "reviewer_ids": [301],
        "publisher_id": 401,
        "paths": ["docs/"],
        "max_files": 5,
        "max_lines": 150,
        "checks": {"test": 1001},
        "release_checks": {"test": 1001},
        "tag_prefix": "maint",
        "expected_assets": [],
        "max_per_day": 3,
        "wait_minutes": 60,
        "expires_utc": "2000-01-01T00:00:00Z",
    }


def expiry(policy):
    stamp = datetime.datetime.strptime(policy["expires_utc"], "%Y-%m-%dT%H:%M:%SZ")
    return int(stamp.replace(tzinfo=datetime.timezone.utc).timestamp())


def validate(p):
    require(isinstance(p, dict) and set(p) == set(example()), "check required policy fields")
    require(re.fullmatch(r"[\w-]+/[\w-][\w.-]*", p["repository"], re.ASCII), "invalid repository")
    for key in ("base", "tag_prefix"):
        require(re.fullmatch("[a-zA-Z0-9_][a-zA-Z0-9_-]{0,60}", p[key]), "invalid " + key)
    require(p["mode"] in ("merge", "release"), "choose merge or release")
    require(re.fullmatch("[a-zA-Z0-9_. -]{1,50}", p["label"]) and p["label"].strip(), "invalid label")
    for key in ("repository_id", "publisher_id"):
        require(forge.positive(p[key]), "invalid " + key)
    for key in ("author_ids", "reviewer_ids"):
        require(
            isinstance(p[key], list) and p[key] and all(map(forge.positive, p[key])), "invalid " + key
        )
    require(set(p["reviewer_ids"]) - {p["publisher_id"]}, "independent reviewer required")
    for key in ("checks", "release_checks"):
        require(
            isinstance(p[key], dict)
            and p[key]
            and all(name.strip() and forge.positive(app) for name, app in p[key].items()),
            "invalid " + key,
        )
    require(
        isinstance(p["paths"], list)
        and p["paths"]
        and all(re.fullmatch(r"(?:[a-zA-Z0-9_-]+/)+", path) for path in p["paths"]),
        "use directory prefixes",
    )
    assets = p["expected_assets"]
    require(
        isinstance(assets, list)
        and len(assets) <= 50
        and len(set(assets)) == len(assets)
        and all(re.fullmatch("[a-zA-Z0-9_-][a-zA-Z0-9_.-]{0,199}", filename) for filename in assets)
        and (not assets or p["mode"] == "release"),
        "invalid release assets",
    )
    for key, cap in (
        ("max_files", 100),
        ("max_lines", 5000),
        ("max_per_day", 100),
        ("wait_minutes", 1440),
    ):
        require(forge.positive(p[key]) and p[key] <= cap, "invalid " + key)
    expiry(p)
    return p


def fingerprint(p):
    return loop.digest(loop.encode(p))


def load(path):
    path = Path(path).resolve()
    require(run.HOME.parent not in path.parents, "place policy outside the project")
    return validate(json.loads(path.read_text(encoding="utf-8")))


def credential(path):
    if path is None:
        return os.getenv(TOKEN)
    require(
        os.name == "posix"
        and run.HOME.parent not in path.resolve().parents
        and path.is_file()
        and not path.is_symlink(),
        "use a private credential file outside the project",
    )
    with path.open(encoding="utf-8") as fp:
        info = os.fstat(fp.fileno())
        require(
            stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid() and not info.st_mode & 0o077,
            "credential must be owner-only",
        )
        value = fp.read(4097).strip()
        require(
            0 < len(value) <= 4096 and not any(c.isspace() for c in value), "invalid credential file"
        )
        return value


def paused(folder):
    return any(os.path.lexists(folder / name) for name in ("PAUSE", "PAUSE-delivery"))


def initialize(db):
    db.executescript(SCHEMA)


def summary(db):
    return [
        {**dict(r), "evidence": json.loads(r["evidence"])}
        for r in db.execute("""SELECT repo,pr,head,base,tag,state,started,updated,
        merged,release_id,detail,evidence FROM delivery ORDER BY updated DESC, rowid DESC LIMIT 20""")
    ]


def active(db):
    return db.execute("SELECT * FROM delivery WHERE state NOT IN ('DONE','RETIRED') LIMIT 1").fetchone()


def transition(db, row, state, detail, **values):
    """Caller holds the delivery process lock. Record transitions before remote writes."""
    now = int(time.time())
    with db:
        assignments = "".join(", " + k + "=?" for k in values)
        changed = db.execute(
            "UPDATE delivery SET state=?,updated=?,detail=?"
            + assignments
            + " WHERE repo=? AND pr=? AND state=?",
            (state, now, detail, *values.values(), row["repo"], row["pr"], row["state"]),
        )
        require(changed.rowcount == 1, "delivery state changed")
        db.execute(
            "INSERT INTO delivery_event VALUES(?,?,?,?,?)", (row["repo"], row["pr"], state, now, detail)
        )
    return {"stage": state, "pr": row["pr"], "detail": detail}


def reserve(db, policy, evidence, tag):
    repo = policy["repository"].lower()
    now = int(time.time())
    with db:
        db.execute("BEGIN IMMEDIATE")
        require(active(db) is None, "another delivery is active")
        count = db.execute(
            "SELECT count(*) FROM delivery WHERE repo=? AND started>?", (repo, now - 86400)
        ).fetchone()[0]
        require(count < policy["max_per_day"], "rolling 24-hour limit reached")
        db.execute(
            """INSERT INTO delivery VALUES(?,?,?,?,?,?,?,'MERGING',?,?,NULL,NULL,?,'merge intent')""",
            (
                repo,
                evidence["number"],
                evidence["head"],
                evidence["base"],
                fingerprint(policy),
                tag,
                secrets.token_hex(16),
                now,
                now,
                json.dumps(evidence),
            ),
        )
        db.execute(
            "INSERT INTO delivery_event VALUES(?,?,'MERGING',?,'merge intent')",
            (repo, evidence["number"], now),
        )
    return active(db)


def next_pr(db, api, p, apply):
    """Inspect one candidate per invocation. Rotate past ineligible or waiting work."""
    repo = p["repository"].lower()
    cursor = db.execute("SELECT * FROM delivery_scan WHERE repo=?", (repo,)).fetchone()
    page, after = (cursor["page"], cursor["after_pr"]) if cursor and apply else (1, 0)
    rows = api.request(
        f"/pulls?state=open&base={p['base']}&sort=created&direction=asc&per_page=50&page={page}"
    )
    number = None
    for pr in rows:
        n = pr["number"]
        if (
            forge.positive(n)
            and n > after
            and forge.eligible(pr, p)
            and not db.execute("SELECT 1 FROM delivery WHERE repo=? AND pr=?", (repo, n)).fetchone()
        ):
            number = n
            break
    if apply:
        with db:
            db.execute(
                "INSERT OR REPLACE INTO delivery_scan VALUES(?,?,?,0)",
                (repo, page if number else page + 1 if len(rows) == 50 else 1, number or 0),
            )
    return number


def check_tag(api, tag, commit):
    ref = api.request("/git/ref/tags/" + tag, optional=True)
    if ref is None:
        return False
    require(
        ref["ref"] == "refs/tags/" + tag
        and ref["object"]["type"] == "commit"
        and ref["object"]["sha"] == commit,
        "tag points elsewhere",
    )
    return True


def assert_unused(api, tag):
    require(
        api.request("/git/ref/tags/" + tag, optional=True) is None
        and api.request("/releases/tags/" + tag, optional=True) is None,
        "tag or release already exists",
    )


def advance(db, api, p, row, guard):
    """Read the remote effect of the previous intent. Never reissue an uncertain write."""
    pr, stage, tag = row["pr"], row["state"], row["tag"]
    if stage == "HOLD":
        return {"stage": stage, "pr": pr, "detail": row["detail"]}
    if int(time.time()) - row["started"] >= p["wait_minutes"] * 60:
        return transition(db, row, "HOLD", "delivery deadline exceeded, reconcile remotely")
    waiting = {"stage": "WAIT", "pr": pr, "for": stage}
    if stage == "MERGING":
        merged = api.request(f"/pulls/{pr}")
        if not merged["merged"]:
            return waiting
        commit = forge.sha(merged["merge_commit_sha"])
        require(
            merged["head"]["sha"] == row["head"]
            and merged["base"]["ref"] == p["base"]
            and merged["base"]["repo"]["id"] == p["repository_id"]
            and (merged.get("merged_by") or {}).get("id") == p["publisher_id"],
            "unexpected merge identity",
        )
        obj = api.request("/git/commits/" + commit)
        require(
            obj["sha"] == commit
            and [parent["sha"] for parent in obj["parents"]] == [row["base"], row["head"]],
            "unexpected merge parents",
        )
        require(forge.protected_tip(api, p) == commit, "branch moved after merge")
        return transition(
            db, row, "MERGED" if p["mode"] == "release" else "DONE", "merge verified", merged=commit
        )
    commit = forge.sha(row["merged"])
    require(p["mode"] == "release", "release permission missing")
    require(forge.protected_tip(api, p) == commit, "branch moved before release")
    if stage == "MERGED":
        checks = forge.successful(api, commit, p["release_checks"])
        if not checks:
            return waiting
        assert_unused(api, tag)
        require(forge.protected_tip(api, p) == commit, "base changed before tagging")
        guard()
        result = transition(
            db,
            row,
            "TAGGING",
            "tag intent",
            evidence=json.dumps(dict(json.loads(row["evidence"]), release_checks=checks)),
        )
        api.request("/git/refs", "POST", {"ref": "refs/tags/" + tag, "sha": commit})
        return result
    require(stage in ("TAGGING", "PUBLISHING"), "unknown delivery stage")
    if not check_tag(api, tag, commit):
        return waiting
    release = api.request("/releases/tags/" + tag, optional=True)
    marker = "<!-- agent-maintainer " + row["marker"] + " -->"
    if stage == "TAGGING":
        require(release is None, "foreign release")
        require(forge.successful(api, commit, p["release_checks"]), "release checks changed")
        require(
            forge.protected_tip(api, p) == commit and check_tag(api, tag, commit),
            "release target changed",
        )
        guard()
        result = transition(db, row, "PUBLISHING", "release intent")
        api.request(
            "/releases",
            "POST",
            {
                "tag_name": tag,
                "target_commitish": commit,
                "name": tag,
                "body": f"Merged #{pr} at {commit}.\n\n{marker}",
                "draft": False,
                "prerelease": False,
                "make_latest": "false",
            },
        )
        return result
    if release is None:
        return waiting
    require(
        release["tag_name"] == tag
        and release["draft"] is False
        and release["prerelease"] is False
        and release["published_at"]
        and release["author"]["id"] == p["publisher_id"]
        and marker in (release.get("body") or "")
        and forge.positive(release["id"]),
        "unexpected release receipt",
    )
    evidence = json.loads(row["evidence"])
    assets = {}
    for name in p["expected_assets"]:
        matches = [item for item in release["assets"] if item["name"] == name]
        if not matches or matches[0]["state"] != "uploaded":
            return {**waiting, "for": "ASSETS"}
        asset = matches[0]
        require(
            len(matches) == 1
            and forge.positive(asset["size"])
            and re.fullmatch("sha256:[0-9a-f]{64}", asset.get("digest") or ""),
            "invalid release asset receipt",
        )
        assets[name] = {"bytes": asset["size"], "digest": asset["digest"]}
    evidence["assets"] = assets
    return transition(
        db,
        row,
        "DONE",
        "published release verified",
        release_id=release["id"],
        evidence=json.dumps(evidence),
    )


def cycle(db, api, p, apply=False, guard=None, number=None):
    validate(p)
    repo = p["repository"].lower()
    cooldown = db.execute("SELECT retry_at FROM delivery_scan WHERE repo=?", (repo,)).fetchone()
    if cooldown and cooldown[0] > time.time():
        return {"stage": "BACKOFF", "retry_at": cooldown[0]}
    try:
        if apply:
            require(guard and expiry(p) > time.time(), "authorization missing or expired")
            guard()
            require(api.request("/user")["id"] == p["publisher_id"], "wrong delivery identity")
            row = active(db)
            if row:
                require(
                    row["repo"] == repo and row["policy"] == fingerprint(p),
                    "open delivery requires original policy or reconciliation",
                )
                try:
                    return advance(db, api, p, row, guard)
                except Refused as exc:
                    return transition(db, active(db), "HOLD", str(exc))
        number = number if number is not None else next_pr(db, api, p, apply)
        if number is None:
            return {"stage": "IDLE"}
        require(forge.positive(number), "invalid PR number")
        try:
            evidence = forge.inspect_pr(api, p, number)
            tag = (
                f"{p['tag_prefix']}-pr{number}-{evidence['head'][:12]}" if p["mode"] == "release" else ""
            )
            if tag:
                assert_unused(api, tag)
        except Refused as exc:
            return {"stage": "SKIP", "pr": number, "detail": str(exc)}
        if not apply:
            return {"stage": "PREVIEW", "tag": tag, "evidence": evidence}
        guard()
        row = reserve(db, p, evidence, tag)
        try:
            api.request(f"/pulls/{number}/merge", "PUT", {"sha": row["head"], "merge_method": "merge"})
        except Refused as exc:
            return transition(db, row, "HOLD", str(exc))
        return {"stage": "MERGING", "pr": number}
    except Unavailable as exc:
        with db:
            db.execute("INSERT OR IGNORE INTO delivery_scan VALUES(?,1,0,0)", (repo,))
            db.execute(
                "UPDATE delivery_scan SET retry_at=? WHERE repo=?",
                (int(time.time()) + max(5, exc.delay) + 1, repo),
            )
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["example", "check", "run", "status", "retire"])
    parser.add_argument("--policy", type=Path)
    parser.add_argument("--token-file", type=Path, help="owner-only POSIX credential file")
    parser.add_argument("--apply", metavar="POLICY_SHA256")
    parser.add_argument("--pr", type=int, help="preview one PR")
    parser.add_argument(
        "--reconciled-head", help="retire a manually reconciled attempt without repeating it"
    )
    args = parser.parse_args()
    if args.action == "example":
        return print(json.dumps(example(), indent=2))
    if args.action in ("run", "check"):
        if not args.policy:
            parser.error("supply --policy")
        p = load(args.policy)
        token = credential(args.token_file)
        if args.action == "check":
            return run.output(
                {
                    "policy_sha256": fingerprint(p),
                    "expired": expiry(p) <= time.time(),
                    "token_present": bool(token),
                    "network": "NOT_RUN",
                }
            )
    folder = run.HOME / "local"
    path = folder / "queue.sqlite"
    require(not folder.is_symlink() and not path.is_symlink(), "linked storage refused")
    folder.mkdir(mode=0o700, exist_ok=True)
    with contextlib.closing(run.connect(path)) as db:
        initialize(db)
        if args.action == "status":
            return run.output(
                {
                    "paused": paused(folder),
                    "last": [
                        {"at": r[0], "result": json.loads(r[1])}
                        for r in db.execute("SELECT at,result FROM delivery_last")
                    ],
                    "deliveries": summary(db),
                    "recent": [
                        dict(r)
                        for r in db.execute("SELECT * FROM delivery_event ORDER BY rowid DESC LIMIT 20")
                    ],
                }
            )
        with loop.exclusive(folder, "delivery"):
            if args.action == "retire":
                row = active(db)
                require(
                    row and row["head"] == args.reconciled_head and paused(folder),
                    "pause first and reconcile the exact active head",
                )
                return run.output(
                    transition(db, row, "RETIRED", "operator reconciled, permanently skipped")
                )

            def guard():
                require(not paused(folder), "paused")
                require(
                    args.apply == fingerprint(p) == fingerprint(load(args.policy))
                    and expiry(p) > time.time(),
                    "policy changed or expired",
                )
                require(token, "missing dedicated token")

            if args.apply is not None:
                require(args.pr is None, "--pr is preview only")
                guard()
            api = forge.GitHub(p["repository"], token)
            result = cycle(db, api, p, args.apply is not None, guard, args.pr)
            if args.apply is not None:
                with db:
                    db.execute(
                        "INSERT OR REPLACE INTO delivery_last VALUES(1,?,?)",
                        (int(time.time()), json.dumps(result)),
                    )
            run.output(result)
            if result["stage"] in ("HOLD", "BACKOFF"):
                sys.exit(2)


if __name__ == "__main__":
    try:
        main()
    except (Refused, Unavailable) as exc:
        sys.exit(str(exc))
    except (OSError, ValueError, TypeError, KeyError, AttributeError, sqlite3.Error) as exc:
        sys.exit("Delivery stopped. Check policy, API evidence and process locks. " + type(exc).__name__)
