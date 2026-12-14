"""Supervise finite maintenance turns. Use one foreground process per lane."""

import argparse
import contextlib
import json
import os
import plistlib
import random
import re
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

if __package__:
    from . import loop, run
else:
    import loop
    import run

SCHEMA = """
CREATE TABLE IF NOT EXISTS keeper (
 lane TEXT PRIMARY KEY, state TEXT, updated INTEGER, last_ok INTEGER, due INTEGER,
 failures INTEGER, attempts INTEGER, deadline INTEGER, result TEXT
);
"""
LANES = ("sources", "jobs", "analysis", "development", "delivery")


def service_unit(kind, lane, plan, interval, timeout, apply=None, token_file=None):
    """Render a user service without enabling it or copying any credential."""
    argv = [
        sys.executable,
        str(Path(__file__).resolve()),
        "run",
        "--lane",
        lane,
        "--plan",
        str(plan),
        "--interval",
        str(interval),
        "--timeout",
        str(timeout),
    ]
    if apply is not None:
        loop.check(lane == "delivery" and re.fullmatch("[a-f0-9]{64}", apply), "expected policy SHA-256")
        argv.extend(["--apply", apply])
    if token_file is not None:
        loop.check(lane == "delivery", "only delivery accepts a credential path")
        argv.extend(["--token-file", str(token_file)])
    label = "org.agent-maintainer." + loop.digest(str(run.HOME).encode())[:12] + "." + lane
    if kind == "launchd":
        return plistlib.dumps(
            {
                "Label": label,
                "ProgramArguments": argv,
                "KeepAlive": True,
                "RunAtLoad": True,
                "ThrottleInterval": 30,
                "ExitTimeOut": timeout + 15,
            }
        ).decode()
    loop.check(all(x.isprintable() for x in argv), "unexpected control character")

    def quote(arg):
        return json.dumps(arg.replace("%", "%%").replace("$", "$$"), ensure_ascii=False)

    return (
        "[Unit]\nDescription="
        + label
        + "\n\n[Service]\nType=simple\nExecStart="
        + " ".join(map(quote, argv))
        + "\nRestart=always\nRestartSec=30\nKillMode=mixed\n"
        + f"TimeoutStopSec={timeout + 15}\n\n[Install]\nWantedBy=default.target\n"
    )


def command(lane, plan, apply, token_file=None):
    prefix = [sys.executable, "-u"]
    if lane == "delivery":
        cmd = prefix + [str(run.HOME / "ship.py"), "run", "--policy", str(plan)]
        if apply is not None:
            loop.check(re.fullmatch("[0-9a-f]{64}", apply), "expected policy SHA-256")
            cmd.extend(["--apply", apply])
        if token_file:
            cmd.extend(["--token-file", str(token_file)])
        return cmd
    loop.check(token_file is None, "only delivery accepts a credential path")
    loop.check(apply is None, "--apply is only valid for delivery")
    if lane in ("sources", "jobs"):
        cfg = json.loads(plan.read_text(encoding="utf-8"))
        loop.check(
            bool({"github", "watch"} & set(cfg)) == (lane == "sources")
            and bool({"job", "jobs"} & set(cfg)) == (lane == "jobs"),
            "use a single-purpose plan",
        )
        return prefix + [str(run.HOME / "loop.py"), "--plan", str(plan), "--cycles", "1"]
    return prefix + [
        str(run.HOME / "desk.py"),
        "worker",
        "--lane",
        lane,
        "--once",
        "--config",
        str(plan),
    ]


def execute(argv, timeout, delivery):
    """Keep credentials out of other lanes. Retain only a bounded, non-sensitive status."""
    env = os.environ.copy()
    if not delivery:
        env.pop("MAINTAINER_GITHUB_TOKEN", None)
    with subprocess.Popen(
        argv,
        cwd=run.HOME.parent,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        env=env,
        start_new_session=os.name == "posix",
    ) as child:
        try:
            raw, _ = child.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            # Give loop.invoke a chance to reap its own external process group.
            if os.name == "posix":
                child.send_signal(signal.SIGINT)
            else:
                child.terminate()
            try:
                child.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.communicate()
            return False, "TIMEOUT"
        if child.returncode:
            return False, "EXIT_" + str(child.returncode)
        if raw.strip().endswith(b" STOPPED"):
            return False, "STOPPED"
        try:
            stage = json.loads(raw).get("stage")
        except (ValueError, AttributeError):
            stage = None
        if stage in (
            "IDLE",
            "WAIT",
            "MERGING",
            "MERGED",
            "TAGGING",
            "PUBLISHING",
            "SKIP",
            "PREVIEW",
            "DONE",
            "idle",
            "verify",
            "review",
            "retro",
            "work",
            "awaiting-approval",
            "intake",
            "classification-budget-exhausted",
        ):
            return True, stage
        return True, "OK"


def statuses(db, now):
    result = []
    for row in db.execute("SELECT * FROM keeper ORDER BY lane"):
        data = dict(row)
        data["stale"] = row["state"] == "STOPPED" or now > row["deadline"]
        result.append(data)
    return result


def record(db, lane, state, now, success, due, failures, attempts, deadline, result):
    with db:
        db.execute(
            "INSERT OR REPLACE INTO keeper VALUES (?,?,?,?,?,?,?,?,?)",
            (lane, state, now, success, due, failures, attempts, deadline, result),
        )


def tick(db, lane, action, interval, timeout, now=time.time, jitter=random.uniform):
    """Called under the lane lock. A leftover RUNNING means the prior supervisor ended."""
    previous = db.execute("SELECT * FROM keeper WHERE lane=?", (lane,)).fetchone()
    start = int(now())
    last = previous["last_ok"] if previous else None
    failures = previous["failures"] if previous else 0
    attempts = previous["attempts"] if previous else 0
    if previous and previous["state"] == "RUNNING":
        ok, result = False, "INTERRUPTED"
    else:
        if previous and previous["due"] > start:
            return previous["due"] - start
        attempts += 1
        record(
            db, lane, "RUNNING", start, last, start, failures, attempts, start + timeout + 15, "STARTED"
        )
        try:
            ok, result = action()
        except (ValueError, OSError, subprocess.SubprocessError, TypeError, KeyError):
            ok, result = False, "START_FAILED"
    end = int(now())
    if ok:
        last, failures, delay, state = end, 0, interval, "SLEEPING"
    else:
        failures += 1
        state = "BACKOFF" if failures < 5 else "COOLDOWN"
        cap = max(900, interval)
        base = min(cap, interval * 2 ** min(failures, 10)) if failures < 5 else cap
        delay = min(cap, base + int(jitter(0, max(1, base // 5))))
    record(db, lane, state, end, last, end + delay, failures, attempts, end + delay + 30, result)
    return delay


def paused(folder, lane):
    return any(os.path.lexists(folder / name) for name in ("PAUSE", "PAUSE-" + lane))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("run", "status", "unit"))
    parser.add_argument("--lane", choices=LANES)
    parser.add_argument("--plan", help="trusted external source, job, desk or delivery configuration")
    parser.add_argument("--format", choices=("launchd", "systemd"))
    parser.add_argument("--token-file", type=Path, help="delivery only, outside the project")
    parser.add_argument("--apply", help="exact delivery policy digest, omitted for preview")
    parser.add_argument("--interval", type=int, default=60)
    parser.add_argument(
        "--timeout", type=int, default=900, help="watchdog seconds for one complete turn"
    )
    parser.add_argument("--ticks", type=int, default=0, help="default 0 runs until interrupted")
    parser.add_argument(
        "--check", action="store_true", help="exit nonzero on missing, stale or failing lanes"
    )
    args = parser.parse_args()
    lane = args.lane
    if args.action != "status":
        if not lane or not args.plan:
            parser.error("run and unit need --lane and --plan")
        plan = Path(args.plan).resolve()
        loop.check(plan.is_file() and run.HOME.parent not in plan.parents, "use an external plan")
        loop.check(
            1 <= args.interval <= 86400 and 1 <= args.timeout <= 86400 and args.ticks >= 0,
            "invalid limits",
        )
        if args.token_file:
            args.token_file = args.token_file.absolute()
            loop.check(
                run.HOME.parent not in args.token_file.resolve().parents, "use an external credential"
            )
        argv = command(lane, plan, args.apply, args.token_file)
        if args.action == "unit":
            if not args.format or args.ticks:
                parser.error("unit needs --format and runs continuously")
            return print(
                service_unit(
                    args.format, lane, plan, args.interval, args.timeout, args.apply, args.token_file
                )
            )
    folder = run.HOME / "local"
    path = folder / "queue.sqlite"
    loop.check(not folder.is_symlink() and not path.is_symlink(), "linked storage refused")
    folder.mkdir(mode=0o700, exist_ok=True)
    with contextlib.closing(run.connect(path)) as db:
        db.executescript(SCHEMA)
        if args.action == "status":
            rows = [r for r in statuses(db, int(time.time())) if not lane or r["lane"] == lane]
            for row in rows:
                row["paused"] = paused(folder, row["lane"])
            run.output(rows)
            if args.check and (
                not rows
                or any(r["paused"] or r["stale"] or r["failures"] or not r["last_ok"] for r in rows)
            ):
                sys.exit(2)
            return
        stop = threading.Event()
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: stop.set())
        with loop.exclusive(folder, "keeper-" + lane):
            remaining = args.ticks

            def action():
                # Pin the command type even if a configuration file was replaced.
                loop.check(
                    command(lane, plan, args.apply, args.token_file) == argv, "worker arguments changed"
                )
                return execute(argv, args.timeout, lane == "delivery")

            while not stop.is_set():
                if paused(folder, lane):
                    if args.ticks:
                        run.output({"lane": lane, "stage": "PAUSED"})
                        return
                    stop.wait(2)
                    continue
                prior = db.execute("SELECT attempts FROM keeper WHERE lane=?", (lane,)).fetchone()
                delay = tick(db, lane, action, args.interval, args.timeout)
                row = db.execute("SELECT * FROM keeper WHERE lane=?", (lane,)).fetchone()
                if prior and prior[0] == row["attempts"]:
                    stop.wait(delay)
                    continue
                run.output(dict(row))
                if remaining:
                    remaining -= 1
                    if not remaining:
                        if row["failures"]:
                            sys.exit(2)
                        return
                stop.wait(delay)
            with db:
                db.execute(
                    "UPDATE keeper SET state='STOPPED',deadline=? WHERE lane=?",
                    (int(time.time()) - 1, lane),
                )


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, sqlite3.Error, TypeError) as exc:
        sys.exit("Keeper stopped. Check lane, plan, storage and lock. " + type(exc).__name__)
