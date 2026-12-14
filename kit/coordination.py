"""One project's shared maintenance queue, team handoffs and chat decisions."""

import json
import re
import secrets
import sqlite3
import time

if __package__:
    from . import loop
    from .channels import Reply
else:
    import loop
    from channels import Reply

SCHEMA = """
CREATE TABLE IF NOT EXISTS desk_worker (name TEXT PRIMARY KEY, seen INTEGER);
CREATE TABLE IF NOT EXISTS desk_project (slot INTEGER PRIMARY KEY, name TEXT);
CREATE TABLE IF NOT EXISTS ticket (
 n INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE NOT NULL
);
CREATE TABLE IF NOT EXISTS receipt (
 channel TEXT, key TEXT, actor TEXT, room TEXT, command TEXT, at INTEGER,
 PRIMARY KEY(channel,key)
);
CREATE TABLE IF NOT EXISTS decision (
 token TEXT PRIMARY KEY, room TEXT, actor TEXT, n INTEGER, fingerprint TEXT,
 action TEXT, team TEXT, until INTEGER, outcome TEXT
);
CREATE TABLE IF NOT EXISTS assignment (
 n INTEGER, rev INTEGER, team TEXT, spec TEXT, state TEXT, author TEXT,
 first_result TEXT, second_result TEXT, updated INTEGER, authority TEXT, PRIMARY KEY(n,rev)
);
CREATE TABLE IF NOT EXISTS watch_chat (
 room TEXT, n INTEGER, actor TEXT, parent TEXT, last TEXT, PRIMARY KEY(room,n,actor)
);
CREATE TABLE IF NOT EXISTS outgoing (
 seq INTEGER PRIMARY KEY, room TEXT, actor TEXT, parent TEXT, payload TEXT, state TEXT, authority TEXT
);
CREATE TABLE IF NOT EXISTS development (
 n INTEGER, rev INTEGER, spec TEXT, state TEXT, requester TEXT, authority TEXT, PRIMARY KEY(n,rev)
);
CREATE TABLE IF NOT EXISTS cursor_chat (name TEXT PRIMARY KEY, offset INTEGER);
"""
HELP = """Project desk
Send a description or /new TEXT to open a ticket.
/queue  /status N  /history N  /teams  /health
/assign N TEAM requests analysis and a second opinion.
/pause N  /resume N  /cancel N act between analysis turns.
/develop N requests a locally scoped patch proposal.
/clarify N TEXT adds evidence to an unresolved report.
/watch N  /unwatch N control updates here. Use queue for new tickets.
/accept N records a human review of a verified patch.
Use the number from /queue. Delivery stays local."""
MENU = (("Queue", "/queue"), ("Teams", "/teams"), ("Help", "/help"))
ROLES = {"viewer": 0, "reporter": 1, "operator": 2, "reviewer": 3}
NAME = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,39}")


def validate(cfg):
    loop.check(
        isinstance(cfg, dict)
        and set(cfg)
        <= {
            "project",
            "rooms",
            "agents",
            "teams",
            "channels",
            "turn_limit",
            "timeout",
            "cards",
            "jobs",
            "auto_triage",
        },
        "unknown configuration option",
    )
    loop.check(
        NAME.fullmatch(cfg["project"]) and type(cfg.get("cards", False)) is bool,
        "invalid project or cards flag",
    )
    for key, default, upper in (("turn_limit", 0, 10000), ("timeout", 120, 1800)):
        value = cfg.get(key, default)
        loop.check(
            type(value) is int and (0 if key == "turn_limit" else 1) <= value <= upper, "invalid " + key
        )
    for name, cmd in cfg["agents"].items():
        loop.check(
            NAME.fullmatch(name)
            and isinstance(cmd, list)
            and cmd
            and cmd[0]
            and all(isinstance(x, str) for x in cmd),
            "invalid adapter",
        )
    loop.check(len(cfg["teams"]) <= 24, "maximum 24 teams per project")
    for name, pair in cfg["teams"].items():
        loop.check(
            NAME.fullmatch(name)
            and isinstance(pair, list)
            and len(pair) == 2
            and pair[0] != pair[1]
            and all(x in cfg["agents"] for x in pair),
            "a team needs two distinct registered agent names",
        )
    loop.check(cfg["channels"] and cfg["rooms"], "configure at least one channel and room")
    for channel, settings in cfg["channels"].items():
        if channel == "telegram":
            loop.check(
                set(settings) == {"token_env"}
                and re.fullmatch("[A-Z_][A-Z0-9_]*", settings["token_env"]),
                "invalid token variable",
            )
        else:
            loop.check(
                channel in ("feishu", "lark")
                and set(settings) == {"profile", "bot_id"}
                and NAME.fullmatch(settings["profile"])
                and settings["bot_id"].startswith("ou_"),
                "invalid bot profile",
            )
    profiles = [s["profile"] for k, s in cfg["channels"].items() if k != "telegram"]
    loop.check(len(set(profiles)) == len(profiles), "use a separate profile for each app")
    for room, users in cfg["rooms"].items():
        channel, sep, chat = room.partition(":")
        loop.check(sep and chat and channel in cfg["channels"] and users, "invalid room")
        for uid, person in users.items():
            loop.check(
                uid
                and uid != "*"
                and set(person) == {"name", "role"}
                and NAME.fullmatch(person["name"])
                and person["role"] in ROLES,
                "invalid member",
            )
    if "auto_triage" in cfg:
        policy = cfg["auto_triage"]
        loop.check(
            set(policy) == {"github", "team", "include_body"}
            and re.fullmatch(r"[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+", policy["github"])
            and policy["team"] in cfg["teams"]
            and type(policy["include_body"]) is bool
            and cfg.get("turn_limit", 0) >= 2,
            "invalid automatic triage policy",
        )
    ids = set()
    for job in cfg.get("jobs", []):
        loop.checked_plan(job)
        loop.check(job["id"] not in ids and "approve" not in job, "duplicate or preapproved job")
        ids.add(job["id"])
    return cfg


def initialize(path, project=None):
    db = loop.run.connect(path)
    db.executescript(loop.SCHEMA + SCHEMA)
    if project is not None:
        try:
            with db:
                db.execute("INSERT OR IGNORE INTO desk_project VALUES(1,?)", (project,))
                loop.check(
                    db.execute("SELECT name FROM desk_project").fetchone()[0] == project,
                    "this queue belongs to another project",
                )
        except Exception:
            db.close()
            raise
    return db


def team_spec(cfg, team):
    pair = cfg["teams"][team]
    return loop.digest(loop.encode([cfg["project"], pair, [cfg["agents"][name] for name in pair]]))


def member(cfg, room, user):
    channel, chat, _ = json.loads(room)
    return cfg["rooms"].get(channel + ":" + chat, {}).get(user)


def authority(cfg, room, user):
    person = member(cfg, room, user)
    if person:
        return loop.encode([room, user, person, cfg["channels"][json.loads(room)[0]]]).decode()


def authorized(cfg, saved):
    if not saved:
        return False
    room, uid, *_ = json.loads(saved)
    return saved == authority(cfg, room, uid)


def queue_reply(db, cfg, event, reply):
    db.execute(
        "INSERT INTO outgoing(room,actor,parent,payload,state,authority) VALUES(?,?,?,?,'NEW',?)",
        (
            event.room,
            event.user,
            event.parent,
            json.dumps(vars(reply)),
            authority(cfg, event.room, event.user),
        ),
    )


def index_cards(db):
    db.execute("""INSERT INTO ticket(id) SELECT id FROM card WHERE NOT EXISTS
                  (SELECT 1 FROM ticket WHERE ticket.id=card.id) ORDER BY rowid""")


def lookup(db, n):
    card = db.execute("SELECT c.* FROM card c JOIN ticket t ON c.id=t.id WHERE t.n=?", (n,)).fetchone()
    if not card:
        return
    task = db.execute("SELECT * FROM assignment WHERE n=? AND rev=?", (n, card["rev"])).fetchone()
    development = db.execute(
        "SELECT * FROM development WHERE n=? AND rev=?", (n, card["rev"])
    ).fetchone()
    if card["state"] == "REVIEW":
        development = db.execute(
            "SELECT * FROM development WHERE n=? AND rev=?", (n, card["rev"] - 2)
        ).fetchone()
    active_rev = card["rev"] - 1 if card["state"] == "REVIEW" else card["rev"]
    journal = loop.turns(db, card["id"], active_rev)
    phase = ""
    if card["state"] in ("ACTIVE", "REVIEW") and card["owner"] == "local-loop":
        if any(v is None for v in journal.values()):
            phase = "Inspect unfinished turn locally"
        elif "review" in journal:
            phase = "Code review " + journal["review"]["verdict"]
        elif "verify" in journal:
            phase = "Tests passed"
        elif "work" in journal:
            phase = "Inspect patch locally before testing"
    if development and card["state"] == "READY":
        phase = "Development " + development["state"]
    checks = (journal.get("verify") or {}).get("checks")
    retro = journal.get("retro") or {}
    reviewed = (
        card["owner"] == "local-loop"
        and card["state"] == "REVIEW"
        and (journal.get("work") or {}).get("candidate") == card["candidate"]
        and (journal.get("verify") or {}).get("candidate") == card["candidate"]
        and (journal.get("review") or {}).get("verdict") == "pass"
        and checks
        and all(check.get("exit") == 0 for check in checks)
        and loop.valid_cause(retro.get("cause"))
        and retro.get("reason")
        and re.fullmatch("[0-9a-f]{64}", card["candidate"])
    )
    return {
        "card": dict(card),
        "task": dict(task) if task else None,
        "verified": bool(reviewed),
        "phase": phase,
        "evidence": loop.digest(loop.encode(journal)),
        "developer": development["requester"] if development else None,
    }


def summary(n, item):
    card, task = item["card"], item["task"]
    text = f"#{n}  {card['state']}  r{card['rev']}"
    if task:
        text += f"  {task['team']} / {task['state']}"
    if item["phase"]:
        text += "  " + item["phase"]
    if item["verified"]:
        text += "  Checks passed. Human review pending."
    return text


def fingerprint(item):
    return loop.digest(loop.encode(item))


def watch(db, e, n, item):
    db.execute(
        "INSERT OR REPLACE INTO watch_chat VALUES (?,?,?,?,?)",
        (e.room, n, e.user, e.parent, summary(n, item)),
    )


def notices(db, cfg):
    """Coalesce changes per room. Never send source, titles, patches or model prose."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM watch_chat WHERE n=0 LIMIT 1").fetchone():
            index_cards(db)
        seen = set()
        for sub in db.execute("SELECT * FROM watch_chat").fetchall():
            room, n, uid = sub["room"], sub["n"], sub["actor"]
            item = lookup(db, n) if n else None
            if (n and not item) or not member(cfg, room, uid):
                db.execute("DELETE FROM watch_chat WHERE room=? AND n=? AND actor=?", (room, n, uid))
                continue
            if n:
                text = summary(n, item)
                cursor = text
            else:
                latest = db.execute("SELECT coalesce(max(n),0) FROM ticket").fetchone()[0]
                cursor = str(latest)
                text = f"{latest - int(sub['last'])} new ticket(s) through #{latest}. Use /queue."
            if sub["last"] == cursor:
                continue
            db.execute(
                "UPDATE watch_chat SET last=? WHERE room=? AND n=? AND actor=?", (cursor, room, n, uid)
            )
            if (room, n) in seen:
                continue
            seen.add((room, n))
            msg = Reply(cfg["project"] + " | " + text, (("Details", f"/status {n}"),) if n else MENU)
            db.execute(
                "INSERT INTO outgoing(room,actor,parent,payload,state,authority) VALUES(?,?,?,?,'NEW',?)",
                (room, uid, sub["parent"], json.dumps(vars(msg)), authority(cfg, room, uid)),
            )


def remaining(db, cfg):
    used = db.execute("SELECT count(*) FROM assignment").fetchone()[0] * 2
    return max(0, cfg.get("turn_limit", 0) - used)


def change(db, cfg, e, person, n, item, action, team, token=None):
    card, task = item["card"], item["task"]
    level = ROLES[person["role"]]
    if level < 2 or (action == "accept" and level < 3):
        return Reply("Reviewer access required." if action == "accept" else "Operator access required.")
    grant = authority(cfg, e.room, e.user)
    team_id = ""
    if action == "assign":
        if team not in cfg["teams"]:
            return Reply("Choose a registered team from /teams.")
        if card["state"] not in ("INBOX", "READY") or task or item["developer"]:
            return Reply("Only an unassigned INBOX or READY revision can be assigned.")
        if remaining(db, cfg) < 2:
            return Reply("Two calls required. Check /health and the local turn_limit.")
        team_id = team_spec(cfg, team)
        note = "Send the title to " + " then ".join(cfg["teams"][team]) + ". Reserve two calls."
    elif action == "develop":
        job = next(
            (j for j in cfg.get("jobs", []) if j["id"] == card["id"] and j["ready_rev"] == card["rev"]),
            None,
        )
        if not job or card["state"] != "READY" or item["developer"]:
            return Reply("A maintainer must scope a local job for this exact READY revision.")
        if task and task["state"] != "ANALYZED":
            return Reply("Resolve the outstanding analysis locally before development.")
        team_id = loop.plan_hash(job)
        note = (
            "Run the pinned baseline check and request one patch proposal. "
            "Candidate execution stays local. Plan " + team_id[:12]
        )
    elif action == "accept":
        if item["developer"] == person["name"]:
            return Reply("A different reviewer must accept the requested patch.")
        if not item["verified"] or (not e.private and token is None):
            return Reply("Use a private chat after checks, review and retrospective pass.")
        note = (
            "Confirm you inspected this exact diff and evidence locally. Record ACCEPTED only.\n"
            + card["candidate"]
        )
    else:
        legal = {
            "pause": {"QUEUED", "CHECKING"},
            "resume": {"PAUSED"},
            "cancel": {"QUEUED", "CHECKING", "PAUSED"},
        }
        if not task or task["state"] not in legal[action]:
            return Reply("This action is unavailable. Active calls finish before control changes.")
        note = action.capitalize() + " the remaining analysis turns for " + task["team"] + "."
    version = fingerprint([cfg["project"], item, team_id, grant])
    if token is None:
        key = secrets.token_urlsafe(12)
        db.execute(
            "INSERT INTO decision VALUES(?,?,?,?,?,?,?,?,'PENDING')",
            (key, e.room, e.user, n, version, action, team, int(time.time()) + 600),
        )
        return Reply(
            f"{cfg['project']} | {summary(n, item)}\n{note}\n"
            f"10 minutes. /confirm {key} or /dismiss {key}",
            (("Confirm", "/confirm " + key), ("Dismiss", "/dismiss " + key)),
        )
    if version != token["fingerprint"]:
        return Reply("The target changed. Request a fresh confirmation.")
    now = int(time.time())
    if action == "assign":
        db.execute(
            "INSERT INTO assignment VALUES(?,?,?,?,'QUEUED',?,NULL,NULL,?,?)",
            (n, card["rev"], team, team_id, person["name"], now, grant),
        )
    elif action == "develop":
        db.execute(
            "INSERT INTO development VALUES(?,?,?,'QUEUED',?,?)",
            (n, card["rev"], team_id, person["name"], grant),
        )
    elif action == "accept":
        # One transaction covers the version test, reviewer receipt and consumed token.
        actor = "chat/" + person["name"]
        db.execute(
            "UPDATE card SET state='ACCEPTED',rev=rev+1 WHERE id=? AND rev=?", (card["id"], card["rev"])
        )
        db.execute(
            "INSERT INTO event(id,rev,state,actor,note,candidate) VALUES(?,?,'ACCEPTED',?,?,?)",
            (
                card["id"],
                card["rev"] + 1,
                actor,
                "Local evidence inspection attested",
                card["candidate"],
            ),
        )
    else:
        state = {
            "pause": "PAUSED",
            "cancel": "CANCELLED",
            "resume": "CHECKING" if task["first_result"] else "QUEUED",
        }[action]
        db.execute(
            "UPDATE assignment SET state=?,updated=? WHERE n=? AND rev=?", (state, now, n, card["rev"])
        )
    item = lookup(db, n)
    watch(db, e, n, item)
    db.execute("UPDATE decision SET outcome='APPLIED' WHERE token=?", (token["token"],))
    return Reply(summary(n, item) + "\nFollowing changes here.", (("Details", f"/status {n}"),))


def route(db, cfg, e, person):
    text = e.text.strip()
    command, _, args = text.partition(" ")
    name = command[1:].lower() if command.startswith("/") else "new"
    if not text.startswith("/"):
        args = text
    args = args.strip()
    index_cards(db)
    if name == "pair":
        return Reply("Pairing is available only during local setup.")
    if name in ("help", "start"):
        return Reply(cfg["project"] + " | " + HELP, MENU)
    if name == "health":
        counts = dict(db.execute("SELECT state,count(*) FROM assignment GROUP BY state"))
        uncertain = db.execute(
            "SELECT count(*) FROM outgoing WHERE state IN ('UNKNOWN','SENDING')"
        ).fetchone()[0]
        text = [
            cfg["project"],
            f"Analysis calls available: {remaining(db, cfg)}",
            f"Unconfirmed deliveries: {uncertain}",
        ]
        text.extend(f"{state}: {count}" for state, count in sorted(counts.items()))
        for worker, at in db.execute("SELECT name,seen FROM desk_worker ORDER BY name"):
            text.append(f"{worker} last seen {max(0, int(time.time()) - at)}s ago")
        for slot, at in db.execute("SELECT slot,updated FROM heartbeat ORDER BY slot"):
            lane = {1: "Sources", 2: "Jobs", 3: "Combined"}[slot]
            text.append(f"{lane} last seen {max(0, int(time.time()) - at)}s ago")
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "keeper" in tables:
            for lane, state, deadline, failures in db.execute(
                "SELECT lane,state,deadline,failures FROM keeper"
            ):
                health = "STALE" if time.time() > deadline else state
                text.append(f"Keeper {lane} {health}, failures {failures}")
        if "delivery" in tables:
            result = db.execute(
                "SELECT pr,state FROM delivery ORDER BY updated DESC,rowid DESC LIMIT 1"
            ).fetchone()
            if result:
                text.append(f"Delivery PR #{result[0]} {result[1]}")
        return Reply("\n".join(text), MENU)
    if name in ("watch", "unwatch") and args == "queue":
        if name == "unwatch":
            db.execute("DELETE FROM watch_chat WHERE room=? AND n=0 AND actor=?", (e.room, e.user))
            return Reply("New ticket alerts stopped for you here.")
        latest = db.execute("SELECT coalesce(max(n),0) FROM ticket").fetchone()[0]
        db.execute(
            "INSERT OR REPLACE INTO watch_chat VALUES (?,?,?,?,?)",
            (e.room, 0, e.user, e.parent, str(latest)),
        )
        return Reply("Following new tickets here. Use /unwatch queue to stop.", MENU)
    if name == "teams":
        lines = [k + "  " + " -> ".join(v) for k, v in cfg["teams"].items()]
        return Reply("\n".join(lines) or "No teams configured.", MENU)
    if name == "queue":
        cards = db.execute("""SELECT n FROM ticket JOIN card USING(id)
                              WHERE state!='CLOSED' ORDER BY n DESC LIMIT 12""").fetchall()
        lines = [summary(row[0], lookup(db, row[0])) for row in cards]
        return Reply(
            cfg["project"] + " | Latest open tickets\n" + ("\n".join(lines) or "No open tickets."),
            tuple((f"#{r[0]}", f"/status {r[0]}") for r in cards[:3]),
        )
    if name == "new":
        if ROLES[person["role"]] < 1:
            return Reply("Reporter access required.")
        if not 1 <= len(args) <= 500 or not args.isprintable():
            return Reply("Send a single line of 1 to 500 printable characters.")
        key = "chat:" + loop.digest(loop.encode([e.channel, e.key]))
        db.execute("INSERT INTO card VALUES(?,?,'INBOX',1,'','')", (key, args))
        index_cards(db)
        n = db.execute("SELECT n FROM ticket WHERE id=?", (key,)).fetchone()[0]
        watch(db, e, n, lookup(db, n))
        return Reply(
            f"#{n} INBOX | Following changes here. No agent started.",
            (("Status", f"/status {n}"), ("Teams", "/teams")),
        )
    if name in ("confirm", "dismiss"):
        row = db.execute(
            """SELECT * FROM decision WHERE token=? AND room=? AND actor=?
                            AND outcome='PENDING' AND until>?""",
            (args, e.room, e.user, int(time.time())),
        ).fetchone()
        if not row:
            return Reply("Expired, used or issued to someone else.")
        db.execute("UPDATE decision SET outcome='DISMISSED' WHERE token=?", (args,))
        if name == "dismiss":
            return Reply("Dismissed. No action taken.")
        target = lookup(db, row["n"])
        if not target:
            return Reply("Ticket unavailable.")
        return change(db, cfg, e, person, row["n"], target, row["action"], row["team"], row)
    if name == "clarify":
        num, _, detail = args.partition(" ")
        if not re.fullmatch("[1-9][0-9]{0,12}", num) or not detail.strip() or not detail.isprintable():
            return Reply("Use /clarify N TEXT with a single line of evidence.")
        n = int(num)
        item = lookup(db, n)
        if (
            not item
            or ROLES[person["role"]] < 2
            or item["card"]["state"] != "INBOX"
            or (item["task"] or {}).get("state")
            not in ("NEEDS_HUMAN", "STOPPED", "ANALYZED", "CANCELLED")
        ):
            return Reply(
                "Only an operator can add evidence after a completed or stopped INBOX analysis."
            )
        title = item["card"]["summary"] + " | " + detail
        if len(title) > 1500:
            return Reply("Combined report exceeds 1500 characters. Keep details local.")
        db.execute("UPDATE card SET summary=?,rev=rev+1 WHERE id=?", (title, item["card"]["id"]))
        db.execute(
            """INSERT INTO event(id,rev,state,actor,note,candidate)
                      VALUES(?,?,'INBOX',?,'Evidence appended','')""",
            (item["card"]["id"], item["card"]["rev"] + 1, "chat/" + person["name"]),
        )
        return Reply(f"Evidence saved for #{n}. Use /assign {n} TEAM for a new assessment.")
    if name not in (
        "status",
        "history",
        "watch",
        "unwatch",
        "assign",
        "pause",
        "resume",
        "cancel",
        "accept",
        "develop",
    ):
        return Reply("Unknown command. Use /help.", MENU)
    parts = args.split()
    if len(parts) != (2 if name == "assign" else 1) or not re.fullmatch("[1-9][0-9]{0,12}", parts[0]):
        return Reply(
            "Use /" + name + " N" + (" TEAM" if name == "assign" else "") + " with a number from /queue."
        )
    n = int(parts[0])
    item = lookup(db, n)
    if not item:
        return Reply("Ticket unavailable. Try /queue.")
    if name == "history":
        lines = [summary(n, item)]
        rows = db.execute(
            """SELECT rev,team,state FROM assignment WHERE n=? ORDER BY rev DESC LIMIT 6""", (n,)
        )
        lines.extend(f"r{r} {team} {state}" for r, team, state in rows)
        rows = db.execute(
            """SELECT rev,stage,status FROM turn WHERE id=? ORDER BY rowid DESC LIMIT 10""",
            (item["card"]["id"],),
        ).fetchall()
        lines.extend(f"r{r} {stage} {status}" for r, stage, status in reversed(rows))
        return Reply("\n".join(lines), MENU)
    if name == "status":
        result = summary(n, item)
        task = item["task"]
        if task and task["first_result"]:
            result += "\nTriage: " + json.loads(task["first_result"])["kind"]
        if task and task["second_result"]:
            result += "\nSecond opinion: " + json.loads(task["second_result"])["verdict"]
        if e.private and ROLES[person["role"]] >= 2:
            title = " ".join(item["card"]["summary"].split())[:200]
            result += "\nReported title (untrusted)\n" + title
        if not task and not item["developer"] and item["card"]["state"] in ("INBOX", "READY"):
            result += f"\n/assign {n} TEAM"
        if task and task["state"] == "NEEDS_HUMAN" and item["card"]["state"] == "INBOX":
            result += f"\nAdd missing evidence with /clarify {n} TEXT"
        if item["card"]["state"] == "READY" and not item["developer"]:
            result += f"\n/develop {n} requires a pinned local job"
        if item["verified"]:
            result += f"\nReviewer: /accept {n} in a private chat after local inspection."
        return Reply(result, (("History", f"/history {n}"), ("Queue", "/queue"), ("Help", "/help")))
    if name == "watch":
        watch(db, e, n, item)
        return Reply(f"Following #{n} here. Use /unwatch {n} to stop.")
    if name == "unwatch":
        db.execute("DELETE FROM watch_chat WHERE room=? AND n=? AND actor=?", (e.room, n, e.user))
        return Reply(f"Your subscription to #{n} ended.")
    return change(db, cfg, e, person, n, item, name, parts[1] if len(parts) > 1 else "")


def receive(db, cfg, event):
    if not event or not all((event.key, event.chat, event.user, event.text)):
        return
    person = member(cfg, event.room, event.user)
    if not person:
        return
    with db:
        db.execute("BEGIN IMMEDIATE")
        cmd = event.text.split(" ", 1)[0].lower()
        audit = cmd if re.fullmatch("/[a-z]{1,12}", cmd) else "report"
        inserted = db.execute(
            "INSERT OR IGNORE INTO receipt VALUES (?,?,?,?,?,?)",
            (event.channel, event.key, person["name"], event.room, audit, int(time.time())),
        )
        if not inserted.rowcount:
            return
        reply = route(db, cfg, event, person)
        queue_reply(db, cfg, event, reply)
        return reply


def develop(db, cfg, root, folder):
    """The host pins each job, including files, baseline, checks and adapters."""
    task = db.execute("SELECT * FROM development WHERE state='QUEUED' ORDER BY rowid LIMIT 1").fetchone()
    if not task:
        return
    try:
        with loop.exclusive(folder):
            with db:
                claimed = db.execute(
                    "UPDATE development SET state='RUNNING' WHERE n=? AND rev=? AND state='QUEUED'",
                    (task["n"], task["rev"]),
                )
                if not claimed.rowcount:
                    return
            try:
                loop.check(authorized(cfg, task["authority"]), "operator grant changed")
                item = lookup(db, task["n"])
                job = next(j for j in cfg["jobs"] if loop.plan_hash(j) == task["spec"])
                loop.check(
                    "approve" not in job
                    and item["card"]["state"] == "READY"
                    and job["id"] == item["card"]["id"]
                    and item["card"]["rev"] == task["rev"],
                    "stale development request",
                )
                result = loop.step(db, root, {"job": job}, cfg.get("timeout", 120))
                loop.check(result["stage"] == "work", "expected a patch proposal")
                state = "PROPOSED"
            except Exception as exc:  # noqa: BLE001 - record stopped attempts without logging private data
                print("Development stopped", task["n"], type(exc).__name__, flush=True)
                state = "STOPPED"
            with db:
                db.execute(
                    "UPDATE development SET state=? WHERE n=? AND rev=?", (state, task["n"], task["rev"])
                )
            return state
    except sqlite3.OperationalError as exc:
        if "locked" not in str(exc):
            raise
        return


def auto_assign(db, cfg):
    """Optional standing permission for one public feed. Chat never triggers this rule."""
    policy = cfg.get("auto_triage")
    if not policy or remaining(db, cfg) < 2:
        return
    index_cards(db)
    row = db.execute(
        """SELECT t.n,c.rev FROM report r JOIN card c USING(id) JOIN ticket t USING(id)
        WHERE c.state='INBOX' AND c.rev=1 AND r.source=? AND NOT EXISTS
        (SELECT 1 FROM assignment a WHERE a.n=t.n)
        ORDER BY t.n LIMIT 1""",
        (policy["github"].lower(),),
    ).fetchone()
    if row:
        team = policy["team"]
        db.execute(
            "INSERT INTO assignment VALUES(?,?,?,?,'QUEUED','feed',NULL,NULL,?,?)",
            (
                row["n"],
                row["rev"],
                team,
                team_spec(cfg, team),
                int(time.time()),
                "feed:" + fingerprint(policy),
            ),
        )


def analyze(db, cfg):
    """Claim one turn before calling a model. Do not replay abandoned calls."""
    if cfg.get("turn_limit", 0) == 0:
        return
    with db:
        db.execute("BEGIN IMMEDIATE")
        auto_assign(db, cfg)
        task = db.execute("""SELECT a.*,c.summary,c.id FROM assignment a
            JOIN ticket t ON a.n=t.n JOIN card c ON t.id=c.id AND c.rev=a.rev
            WHERE a.state IN ('QUEUED','CHECKING') ORDER BY a.updated,a.rowid LIMIT 1""").fetchone()
        if not task:
            return
        n, rev, team = task["n"], task["rev"], task["team"]
        second = task["state"] == "CHECKING"
        stage = "REVIEWING" if second else "ANALYZING"
        db.execute(
            "UPDATE assignment SET state=?,updated=? WHERE n=? AND rev=?",
            (stage, int(time.time()), n, rev),
        )
    try:
        loop.check(team_spec(cfg, team) == task["spec"], "team changed")
        agent = cfg["teams"][team][int(second)]
        payload = {"report": task["summary"]}
        grant = task["authority"]
        if grant.startswith("feed:"):
            policy = cfg.get("auto_triage")
            loop.check(policy and grant == "feed:" + fingerprint(policy), "feed policy changed")
            if policy["include_body"]:
                payload["body"] = db.execute(
                    "SELECT body FROM report WHERE id=?", (task["id"],)
                ).fetchone()[0]
        else:
            loop.check(authorized(cfg, grant), "operator grant changed")
        if second:
            payload["triage"] = json.loads(task["first_result"])
        result = loop.ask(
            cfg["agents"][agent], "assessment" if second else "intake", payload, cfg.get("timeout", 120)
        )
        state = "CHECKING"
        if second:
            state = (
                "ANALYZED"
                if result["verdict"] == "pass" and payload["triage"]["kind"] != "unknown"
                else "NEEDS_HUMAN"
            )
        data = json.dumps(result)
    except Exception as exc:  # noqa: BLE001 - record stopped attempts without logging private data
        state, data = "STOPPED", None
        print("Analysis stopped", n, type(exc).__name__, flush=True)
    with db:
        column = "second_result" if second else "first_result"
        db.execute(
            f"UPDATE assignment SET state=?,{column}=?,updated=? WHERE n=? AND rev=? AND state=?",
            (state, data, int(time.time()), n, rev, stage),
        )
    return state
