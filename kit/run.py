"""One-project queue. No shell execution, network, scheduler or model dependency."""
import argparse
import datetime
import json
import sqlite3
import sys
import tempfile
from pathlib import Path

HOME = Path(__file__).resolve().parent
EDGES = {"INBOX": {"READY", "CLOSED"}, "READY": {"ACTIVE"}, "ACTIVE": {"REVIEW"},
         "REVIEW": {"ACCEPTED", "ACTIVE"}, "ACCEPTED": {"CLOSED", "ACTIVE"},
         "BLOCKED": {"READY"}, "CLOSED": set()}
PROMPTS = ("intake", "work", "review", "retro")
SCHEMA = """
CREATE TABLE IF NOT EXISTS card (
 id TEXT PRIMARY KEY, summary TEXT, state TEXT, rev INTEGER,
 owner TEXT, candidate TEXT
);
CREATE TABLE IF NOT EXISTS event (
 id TEXT, rev INTEGER, state TEXT, actor TEXT, note TEXT, candidate TEXT,
 at TEXT DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(id, rev)
);
CREATE TABLE IF NOT EXISTS lesson (
 cause TEXT, day TEXT, evidence TEXT, PRIMARY KEY(cause, day, evidence)
);
"""


def output(value):
    print(json.dumps(value, ensure_ascii=False))


def connect(path):
    db = sqlite3.connect(path, timeout=5)
    db.row_factory = sqlite3.Row
    db.executescript(SCHEMA)
    return db


def required(*values):
    if not all(x and x.strip() for x in values):
        raise ValueError("missing non-blank input or evidence")


def add(db, key, summary):
    required(key, summary)
    with db:
        db.execute("INSERT OR IGNORE INTO card VALUES (?,?,'INBOX',1,'','')", (key, summary))
        row = db.execute("SELECT * FROM card WHERE id=?", (key,)).fetchone()
        if row["summary"] != summary:
            raise ValueError("key already exists with a different summary; reconcile sources")
        return dict(row)


def move(db, key, rev, state, actor, note, candidate=""):
    required(actor, note)
    actor = actor.strip()
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM card WHERE id=?", (key,)).fetchone()
        if not row or row["rev"] != rev:
            raise ValueError("unknown task or stale revision; refresh first")
        old, owner, version = row["state"], row["owner"], row["candidate"]
        if state not in EDGES[old] and not (state == "BLOCKED" and old not in ("BLOCKED", "CLOSED")):
            raise ValueError(f"invalid transition {old} -> {state}")
        if old == "ACTIVE" and actor != owner:
            raise ValueError("only the current owner can submit or block active work")
        if state == "REVIEW":
            required(candidate)
            version = candidate
        elif state == "ACCEPTED":
            if actor == owner or candidate != version:
                raise ValueError("need separate reviewer and the reviewed version")
        elif state == "CLOSED" and old == "ACCEPTED":
            if candidate != version:
                raise ValueError("candidate changed; reopen work first")
        elif state == "ACTIVE":
            if old == "READY":
                owner = actor
            version = ""
        elif state == "READY":
            owner, version = "", ""
        db.execute("UPDATE card SET state=?,rev=rev+1,owner=?,candidate=? WHERE id=?",
                   (state, owner, version, key))
        db.execute("INSERT INTO event(id,rev,state,actor,note,candidate) VALUES(?,?,?,?,?,?)",
                   (key, rev+1, state, actor, note, version))
        return dict(db.execute("SELECT * FROM card WHERE id=?", (key,)).fetchone())


def lesson(db, cause, day, evidence):
    required(cause, evidence)
    day = datetime.date.fromisoformat(day).isoformat()
    with db:
        db.execute("INSERT OR IGNORE INTO lesson VALUES (?,?,?)", (cause, day, evidence))
        rows = db.execute("SELECT day,evidence FROM lesson WHERE cause=? ORDER BY day", (cause,))
        records = [dict(r) for r in rows]
        n = len({r["day"] for r in records})
        return dict(cause=cause, days=n, proposal=n >= 3, records=records)


def prompt(kind):
    def read(name):
        return (HOME / (name + ".md")).read_text(encoding="utf-8")
    loops = read("LOOPS").split("\n")
    instructions = [l for l in loops if l.startswith("> ")]
    if len(instructions) != len(PROMPTS):
        raise ValueError("unexpected LOOPS.md format")
    return "\n".join([read("PROJECT"), read("FLOW"), read("CARD"),
                      instructions[PROMPTS.index(kind)], read("LOOPS").split("## Operating limits")[-1]])


def demo():
    with tempfile.TemporaryDirectory() as tmp:
        db = connect(Path(tmp) / "example.sqlite")
        try:
            output(add(db, "doc-1", "Broken link / simulated"))
            for rev, (state, actor, note, version) in enumerate([
                ("READY", "lead", "example only", ""),
                ("ACTIVE", "writer", "claim", ""),
                ("REVIEW", "writer", "old link missing, new link resolves", "draft-2"),
                ("ACCEPTED", "peer", "checked draft-2 link", "draft-2"),
                ("CLOSED", "lead", "simulation ended, nothing published", "draft-2")
            ], 1):
                output(move(db, "doc-1", rev, state, actor, note, version))
            for day in (1, 1, 2, 3):
                result = lesson(db, "links", f"2026-01-{day:02}", f"example-{day}")
            output(result)
        finally:
            db.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    for cmd in ("doctor", "demo", "list"):
        subs.add_parser(cmd)
    subs.add_parser("prompt").add_argument("kind", choices=PROMPTS)
    subs.add_parser("show").add_argument("key")
    p = subs.add_parser("add")
    p.add_argument("key")
    p.add_argument("summary")
    p = subs.add_parser("move")
    p.add_argument("key")
    p.add_argument("rev", type=int)
    p.add_argument("state", choices=EDGES)
    p.add_argument("actor")
    p.add_argument("note")
    p.add_argument("--candidate", default="")
    p = subs.add_parser("lesson")
    p.add_argument("cause")
    p.add_argument("day")
    p.add_argument("evidence")
    a = parser.parse_args()
    if a.action == "demo":
        return demo()
    if a.action == "doctor":
        for kind in PROMPTS:
            required(prompt(kind))
        unknown = (HOME / "PROJECT.md").read_text(encoding="utf-8").count("UNKNOWN")
        output(dict(files="PASS", unknown_fields=unknown, host_loading="NOT_RUN",
                    project_tests="NOT_RUN", scheduler="NOT_CHECKED"))
        return
    if a.action == "prompt":
        return print(prompt(a.kind))

    folder = HOME / "local"
    path = folder / "queue.sqlite"
    if folder.is_symlink() or path.is_symlink():
        raise ValueError("refusing linked local storage")
    folder.mkdir(mode=0o700, exist_ok=True)
    db = connect(path)
    try:
        if a.action == "add":
            output(add(db, a.key, a.summary))
        elif a.action == "move":
            output(move(db, a.key, a.rev, a.state, a.actor, a.note, a.candidate))
        elif a.action == "list":
            output([dict(r) for r in db.execute("SELECT * FROM card ORDER BY id")])
        elif a.action == "show":
            row = db.execute("SELECT * FROM card WHERE id=?", (a.key,)).fetchone()
            if not row:
                raise ValueError("unknown task")
            history = db.execute("SELECT * FROM event WHERE id=? ORDER BY rev", (a.key,))
            output(dict(card=dict(row), events=[dict(e) for e in history]))
        elif a.action == "lesson":
            output(lesson(db, a.cause, a.day, a.evidence))
    finally:
        db.close()


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, sqlite3.Error) as exc:
        sys.exit(f"STOP: {exc}")
