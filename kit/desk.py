"""Connect one maintenance queue to dedicated chat bots. No inbound server."""

import argparse
import contextlib
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

if __package__:
    from . import channels as ch
    from . import coordination as co
    from . import loop, run
else:
    import channels as ch
    import coordination as co
    import loop
    import run


MESSAGE_EVENT = "im.message.receive_v1"


def placeholders(cfg):
    return any(
        k in ("telegram:123", "feishu:oc_replace_chat", "lark:oc_replace_chat") for k in cfg["rooms"]
    )


def private_config(path):
    path = Path(path).resolve()
    loop.check(run.HOME.parent not in path.parents, "place the configuration outside the project")
    return co.validate(json.loads(path.read_text(encoding="utf-8")))


def report(where, error):
    # Provider exceptions may contain request URLs, access tokens or private data.
    print(where, type(error).__name__, file=sys.stderr, flush=True)


def telegram_poll(db, cfg, api, username, namespace):
    row = db.execute("SELECT offset FROM cursor_chat WHERE name=?", (namespace,)).fetchone()
    updates = api(
        "getUpdates",
        {
            "timeout": 20,
            "offset": row[0] if row else 0,
            "allowed_updates": ["message", "callback_query"],
            "limit": 30,
        },
    )
    for update in updates:
        try:
            event = ch.telegram_event(update, username)
        except (TypeError, ValueError, KeyError, AttributeError) as exc:
            report("Ignored Telegram event", exc)
            event = None
        co.receive(db, cfg, event)
        with db:
            db.execute(
                "INSERT OR REPLACE INTO cursor_chat VALUES (?,?)", (namespace, update["update_id"] + 1)
            )
        if update.get("callback_query"):
            try:
                api("answerCallbackQuery", {"callback_query_id": update["callback_query"]["id"]})
            except Exception as exc:  # noqa: BLE001 - an ack failure must not replay a decision
                report("Telegram button acknowledgement failed", exc)


def stream_lark(cfg, brand, key, stop, accept):
    settings = cfg["channels"][brand]
    cmd = ["lark-cli", "--profile", settings["profile"], "event", "consume", key, "--as", "bot"]
    # A pipe held open keeps an unbounded CLI consumer alive until shutdown.
    with subprocess.Popen(
        cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    ) as proc:
        ready = threading.Event()

        def monitor():
            for raw in proc.stderr:
                if raw.strip() == ("[event] ready event_key=" + key).encode():
                    ready.set()
                    print(brand, key, "ready", file=sys.stderr, flush=True)
                elif b"drop" in raw.lower():
                    print(brand, key, "possible event loss", file=sys.stderr, flush=True)

        threading.Thread(target=monitor, daemon=True).start()
        deadline = time.monotonic() + 30

        def shutdown():
            while proc.poll() is None:
                if stop.wait(0.5) or (not ready.is_set() and time.monotonic() >= deadline):
                    proc.terminate()
                    return

        watcher = threading.Thread(target=shutdown, daemon=True)
        watcher.start()
        try:
            while not ready.wait(0.1):
                loop.check(proc.poll() is None and not stop.is_set(), "Lark consumer failed to start")
            for line in proc.stdout:
                try:
                    event = ch.lark_event(json.loads(line), brand, settings["bot_id"])
                except (TypeError, ValueError, KeyError, AttributeError) as exc:
                    report("Ignored " + brand + " event", exc)
                    continue
                if event:
                    accept(event)
                if stop.is_set():
                    break
        finally:
            if proc.poll() is None:
                proc.terminate()
        code = proc.wait()
        if not stop.is_set():
            print(brand, key, "consumer exited", code, file=sys.stderr, flush=True)
            raise RuntimeError("consumer disconnected")


def lark_send(cfg, brand, chat, parent, reply, nonce):
    profile = cfg["channels"][brand]["profile"]
    cmd = ["lark-cli", "--profile", profile, "im"]
    cmd += (
        ["+messages-reply", "--message-id", parent] if parent else ["+messages-send", "--chat-id", chat]
    )
    cmd += ["--as", "bot", "--idempotency-key", nonce, "--format", "json"]
    if cfg.get("cards") and reply.buttons:
        cmd += ["--msg-type", "interactive", "--content", json.dumps(ch.lark_card(reply))]
    else:
        cmd += ["--text", reply.text]
    result = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, timeout=25, check=True)
    response = json.loads(result.stdout)
    loop.check(
        response.get("ok") is True
        and response.get("identity") == "bot"
        and response["data"].get("message_id"),
        "missing bot receipt",
    )


def deliver(db, cfg, brand, api=None):
    """Reserve before sending. A lost acknowledgement requires manual reconciliation."""
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            """SELECT * FROM outgoing WHERE state='NEW' AND room LIKE ?
                            ORDER BY seq LIMIT 1""",
            ('["' + brand + '",%',),
        ).fetchone()
        if not row:
            return
        seq = row["seq"]
        if not co.authorized(cfg, row["authority"]):
            db.execute("UPDATE outgoing SET state='REVOKED' WHERE seq=?", (seq,))
            return
        db.execute("UPDATE outgoing SET state='SENDING' WHERE seq=?", (seq,))
    _, chat, topic = json.loads(row["room"])
    reply = ch.Reply(**json.loads(row["payload"]))
    try:
        if brand == "telegram":
            answer = api("sendMessage", ch.telegram_payload(reply, chat, topic))
            loop.check(answer.get("message_id") and str(answer["chat"]["id"]) == chat, "bad receipt")
        else:
            lark_send(cfg, brand, chat, row["parent"], reply, str(uuid.uuid4()))
        status = "SENT"
    except Exception as exc:  # noqa: BLE001 - ambiguous delivery must never retry
        report(brand + " delivery needs attention", exc)
        status = "UNKNOWN"
    with db:
        db.execute("UPDATE outgoing SET state=? WHERE seq=?", (status, seq))
    return status


def telegram_client(settings):
    token = os.environ[settings["token_env"]]

    def api(method, data):
        return ch.telegram_api(token, method, data)

    me = api("getMe", {})
    loop.check(not api("getWebhookInfo", {}).get("url"), "existing webhook, use another bot")
    return api, me


def identify(cfg, brand):
    """Print a proposed viewer entry only after a matching message. Never auto-enroll."""
    settings = cfg["channels"][brand]
    code = secrets.token_hex(6)
    stop = threading.Event()
    found = []

    def accept(event):
        if event and event.text == "/pair " + code and not found:
            found.append(event)
            stop.set()

    print(
        "Within two minutes, send this to your dedicated bot: /pair " + code, file=sys.stderr, flush=True
    )
    if brand == "telegram":
        api, me = telegram_client(settings)
        deadline = time.monotonic() + 120
        offset = 0
        while not stop.is_set() and time.monotonic() < deadline:
            for update in api(
                "getUpdates", {"timeout": 10, "offset": offset, "allowed_updates": ["message"]}
            ):
                offset = update["update_id"] + 1
                accept(ch.telegram_event(update, me["username"]))
    else:
        timer = threading.Timer(120, stop.set)
        timer.start()
        try:
            stream_lark(cfg, brand, MESSAGE_EVENT, stop, accept)
        finally:
            timer.cancel()
    loop.check(found, "no matching message")
    e = found[0]
    return {e.channel + ":" + e.chat: {e.user: {"name": "replace_me", "role": "viewer"}}}


def service(path, cfg):
    stop = threading.Event()
    workers = []

    def launch(label, work, interval):
        def serve():
            delay = 1
            with contextlib.closing(run.connect(path)) as db:
                while not stop.is_set():
                    try:
                        work(db)
                        delay = 1
                        stop.wait(interval)
                    except Exception as exc:  # noqa: BLE001 - reconnect each transport independently
                        report(label + " disconnected", exc)
                        stop.wait(delay)
                        delay = min(60, delay * 2)

        workers.append(threading.Thread(target=serve, name=label, daemon=True))

    for brand, settings in cfg["channels"].items():
        api = None
        if brand == "telegram":
            api, me = telegram_client(settings)
            launch(
                "telegram",
                lambda db, fn=api, me=me: telegram_poll(
                    db, cfg, fn, me["username"], "telegram:" + str(me["id"])
                ),
                0,
            )
        else:
            loop.check(shutil.which("lark-cli"), "install lark-cli")
            keys = [MESSAGE_EVENT]
            if cfg.get("cards"):
                keys.append("card.action.trigger")
            for key in keys:
                launch(
                    brand + " " + key,
                    lambda db, b=brand, k=key: stream_lark(
                        cfg, b, k, stop, lambda event: co.receive(db, cfg, event)
                    ),
                    1,
                )
        launch(brand + " replies", lambda db, b=brand, fn=api: deliver(db, cfg, b, fn), 1)
    launch("notifications", lambda db: co.notices(db, cfg), 2)
    for worker in workers:
        worker.start()
    print("Chat workers starting. Verify each room with /help.", flush=True)
    try:
        while not stop.wait(2):
            loop.check(all(w.is_alive() for w in workers), "chat thread stopped")
    finally:
        stop.set()
        for worker in workers:
            worker.join(timeout=2)


def demo():
    """Exercise the two handoffs with deterministic, local text adapters."""
    with tempfile.TemporaryDirectory() as tmp:
        cfg = example(["telegram", "feishu", "lark"])
        cfg["turn_limit"] = 2
        for agent, data in [
            ("analyst", {"kind": "bug", "reason": "A previously valid row is lost."}),
            ("checker", {"verdict": "uncertain", "reason": "A sample input is missing."}),
        ]:
            cfg["agents"][agent] = [sys.executable, "-c", "print(" + repr(json.dumps(data)) + ")"]
        with contextlib.closing(co.initialize(Path(tmp) / "demo.sqlite")) as db:

            def send(brand, text, idx):
                chat, user = (
                    ("123", "123") if brand == "telegram" else ("oc_replace_chat", "ou_replace_user")
                )
                result = co.receive(db, cfg, ch.Event(brand, str(idx), chat, user, text, private=True))
                print(brand, result.text.split("10 minutes.")[0].strip())
                return result

            send("telegram", "The import dialog drops the last row", 1)
            result = send("feishu", "/assign 1 triage", 2)
            send("feishu", result.buttons[0][1], 3)
            for expected in ("CHECKING", "NEEDS_HUMAN"):
                loop.check(co.analyze(db, cfg) == expected, "unexpected demo turn")
                co.notices(db, cfg)
            send("lark", "/status 1", 4)
            send("telegram", "/history 1", 5)
            print("Demo finished. Scripted replies only. No network, model calls or persistent changes.")


def example(brands=("telegram",)):
    cfg = {
        "project": "sample",
        "channels": {"telegram": {"token_env": "TELEGRAM_BOT_TOKEN"}},
        "rooms": {"telegram:123": {"123": {"name": "alex", "role": "operator"}}},
        "teams": {"triage": ["analyst", "checker"]},
        "turn_limit": 0,
        "agents": {"analyst": ["/absolute/path/to/analyst"], "checker": ["/absolute/path/to/checker"]},
    }

    if "telegram" not in brands:
        cfg["channels"].clear()
        cfg["rooms"].clear()
    for brand in brands:
        if brand != "telegram":
            cfg["channels"][brand] = {"profile": brand + "_desk", "bot_id": "ou_replace_bot"}
            cfg["rooms"][brand + ":oc_replace_chat"] = {
                "ou_replace_user": {"name": "alex", "role": "operator"}
            }
    return cfg


def worker(db, cfg, folder, lanes, once):
    for settings in cfg["channels"].values():
        if "token_env" in settings:
            os.environ.pop(settings["token_env"], None)
    while True:
        for lane in lanes:
            with db:
                db.execute("INSERT OR REPLACE INTO desk_worker VALUES(?,?)", (lane, int(time.time())))
            result = (
                co.develop(db, cfg, run.HOME.parent, folder)
                if lane == "development"
                else co.analyze(db, cfg)
            )
            if result:
                print(lane, result, flush=True)
                if once:
                    return
        if once:
            return
        time.sleep(2)


def main():
    os.environ.pop("MAINTAINER_GITHUB_TOKEN", None)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "action", choices=["example", "demo", "doctor", "identify", "listen", "worker", "inspect"]
    )
    parser.add_argument("--config", type=Path)
    parser.add_argument("--once", action="store_true", help="worker only, one turn")
    parser.add_argument(
        "--channel",
        action="append",
        choices=["telegram", "feishu", "lark"],
        help="select one channel for identify, repeat to combine for example",
    )
    parser.add_argument(
        "--lane",
        choices=["analysis", "development"],
        help="worker only, run each lane in its own process",
    )
    parser.add_argument("--send", action="store_true", help="enable live bot replies for listen")
    args = parser.parse_args()
    if args.action == "listen" and not args.send:
        parser.error("listen sends live replies. Use --send only after approval")
    if args.action == "demo":
        return demo()
    if args.action == "example":
        return print(json.dumps(example(args.channel or ["telegram"]), indent=2))
    if not args.config:
        parser.error("provide --config outside the project")
    try:
        cfg = private_config(args.config)
    except json.JSONDecodeError as exc:
        parser.error(f"Invalid JSON on line {exc.lineno}, column {exc.colno}")
    except (OSError, ValueError, TypeError, AttributeError, KeyError) as exc:
        parser.error("Check configuration file, fields and types. " + type(exc).__name__)
    if args.action == "identify":
        if not args.channel or len(args.channel) != 1 or args.channel[0] not in cfg["channels"]:
            parser.error("select one configured --channel")
        return run.output(identify(cfg, args.channel[0]))
    if args.action == "doctor":
        checks = {"configuration": "PASS", "network": "NOT_RUN", "live_delivery": "NOT_RUN"}
        for brand, settings in cfg["channels"].items():
            if brand == "telegram":
                checks[brand] = "token present" if os.getenv(settings["token_env"]) else "token missing"
            else:
                checks[brand] = "CLI present" if shutil.which("lark-cli") else "CLI missing"
        checks["missing_adapters"] = [
            name for name, cmd in cfg["agents"].items() if not shutil.which(cmd[0])
        ]
        checks["turn_limit"] = cfg.get("turn_limit", 0)
        checks["placeholders"] = placeholders(cfg)
        checks["auto_triage"] = cfg.get("auto_triage", False)
        return run.output(checks)
    if args.action == "listen" and placeholders(cfg):
        parser.error("replace the sample rooms before listening")
    folder = run.HOME / "local"
    path = folder / "queue.sqlite"
    loop.check(not folder.is_symlink() and not path.is_symlink(), "linked storage refused")
    folder.mkdir(mode=0o700, exist_ok=True)
    with contextlib.closing(co.initialize(path, cfg["project"])) as db:
        if args.action == "inspect":
            with db:
                co.index_cards(db)
            run.output(
                {
                    "workers": dict(db.execute("SELECT name,seen FROM desk_worker")),
                    "remaining": co.remaining(db, cfg),
                    "delivery": dict(db.execute("SELECT state,count(*) FROM outgoing GROUP BY state")),
                    "tickets": [
                        dict(r) for r in db.execute("SELECT * FROM ticket ORDER BY n DESC LIMIT 50")
                    ],
                    "development": [
                        dict(r)
                        for r in db.execute("SELECT * FROM development ORDER BY rowid DESC LIMIT 20")
                    ],
                    "assignments": [
                        dict(r)
                        for r in db.execute("SELECT * FROM assignment ORDER BY rowid DESC LIMIT 20")
                    ],
                }
            )
            return
        lanes = [args.lane] if args.lane else ["analysis", "development"]
        with contextlib.ExitStack() as locks:
            for name in ["listen"] if args.action == "listen" else lanes:
                locks.enter_context(loop.exclusive(folder, "desk-" + name))
            if args.action == "listen":
                return service(path, cfg)
            return worker(db, cfg, folder, lanes, args.once)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
    except Exception as exc:  # noqa: BLE001 - provider errors may expose tokens
        report("Desk stopped. Check configuration, credentials and process locks.", exc)
        sys.exit(1)
