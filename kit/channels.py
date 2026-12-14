"""Translate events from authenticated chat clients. Never interpret message text as code."""

import json
import re
import time
import urllib.request
from dataclasses import dataclass

if __package__:
    from .chat import NoRedirect
else:
    from chat import NoRedirect


@dataclass(frozen=True)
class Event:
    channel: str
    key: str
    chat: str
    user: str
    text: str
    topic: str = ""
    private: bool = False
    parent: str = ""

    @property
    def room(self):
        return json.dumps([self.channel, self.chat, self.topic], separators=(",", ":"))


@dataclass(frozen=True)
class Reply:
    text: str
    buttons: tuple = ()


def fresh(value, divisor=1):
    return -30 <= time.time() - int(value) / divisor <= 300


def telegram_event(update, username):
    """Accept fresh messages and button clicks. Ignore edits, forwarded messages and bots."""
    callback = update.get("callback_query")
    msg = (callback or {}).get("message") if callback else update.get("message")
    if not msg or "forward_origin" in msg or "sender_chat" in msg:
        return
    sender = (callback or msg)["from"]
    chat = msg["chat"]
    private = chat["type"] == "private"
    if sender.get("is_bot") is not False or chat["type"] not in ("group", "supergroup", "private"):
        return
    if callback:
        text = callback.get("data", "")
        # Telegram dates the original keyboard, not the click. Decisions expire in SQLite.
        if not button_command(text):
            return
        key = "button:" + callback["id"]
    else:
        if not fresh(msg["date"]):
            return
        text = msg.get("text", "").strip()
        mention = "@" + username
        if text.lower().startswith(mention.lower() + " "):
            text = text[len(mention) :].strip()
        else:
            cmd = re.match(r"^/([a-z_]+)@(\w+)(?=\s|$)", text, re.IGNORECASE)
            if cmd and cmd[2].lower() == username.lower():
                text = "/" + cmd[1] + text[cmd.end() :]
            elif cmd or not private:
                return
        key = "message:" + str(chat["id"]) + ":" + str(msg["message_id"])
    if text:
        return Event(
            "telegram",
            key,
            str(chat["id"]),
            str(sender["id"]),
            text,
            str(msg.get("message_thread_id", "")),
            private,
        )


def lark_event(row, brand, bot_id):
    """Consume the flattened event schema produced by lark-cli, including card actions."""
    if brand not in ("feishu", "lark"):
        raise ValueError("invalid brand")
    chat = row["chat_id"]
    if "action_value" in row:
        if row["action_tag"] != "button" or not fresh(row["timestamp"], 1000):
            return
        cmd = json.loads(row["action_value"])["command"]
        if button_command(cmd):
            return Event(
                brand,
                "button:" + row["event_id"],
                chat,
                row["operator_id"],
                cmd,
                parent=row["message_id"],
            )
        return
    if (
        "update_time" in row
        or row.get("sender_type") != "user"
        or row.get("message_type") != "text"
        or not fresh(row["create_time"], 1000)
    ):
        return
    text = row["content"].strip()
    private = row["chat_type"] == "p2p"
    if not private:
        mentions = [m for m in row.get("mentions", []) if m.get("id") == bot_id]
        if row["chat_type"] != "group" or not mentions:
            return
        for tag in (mentions[0].get("key"), "@" + mentions[0].get("name", "")):
            if tag and len(tag) > 1 and text.startswith(tag):
                text = text[len(tag) :].strip()
                break
        else:
            return
    if text:
        return Event(
            brand,
            "message:" + row["message_id"],
            chat,
            row["sender_id"],
            text,
            private=private,
            parent=row["message_id"],
        )


def button_command(text):
    return isinstance(text, str) and re.fullmatch(
        r"/(?:(?:status|history) [0-9]{1,13}|queue|teams|help|confirm [A-Za-z0-9_-]{16}|dismiss [A-Za-z0-9_-]{16})",
        text,
    )


def telegram_payload(reply, chat, topic=""):
    data = {"chat_id": chat, "text": reply.text, "link_preview_options": {"is_disabled": True}}
    if topic:
        data["message_thread_id"] = int(topic)
    if reply.buttons:
        data["reply_markup"] = {
            "inline_keyboard": [
                [{"text": label, "callback_data": command} for label, command in reply.buttons]
            ]
        }
    return data


def lark_card(reply):
    elements = [{"tag": "div", "text": {"tag": "plain_text", "content": reply.text}}]
    for label, command in reply.buttons:
        elements.append(
            {
                "tag": "button",
                "text": {"tag": "plain_text", "content": label},
                "type": "default",
                "behaviors": [{"type": "callback", "value": {"command": command}}],
            }
        )
    return {"schema": "2.0", "body": {"elements": elements}}


def telegram_api(token, method, data):
    request = urllib.request.Request(
        "https://api.telegram.org/bot" + token + "/" + method,
        json.dumps(data).encode(),
        {"Content-Type": "application/json"},
    )
    with urllib.request.build_opener(NoRedirect).open(request, timeout=35) as response:
        result = json.loads(response.read(4_000_001))
    if result.get("ok") is not True:
        raise ValueError("Telegram request failed")
    return result["result"]
