"""Pilot-only paid channel publishing. Durable queue; ambiguous sends never retry."""
import json
import os
import re
import sqlite3
import time
import uuid
import urllib.request
from contextlib import closing
from pathlib import Path

CHANNEL = "@harikakanalim"

def validate(stars, media, caption):
    if type(stars) is not int or not 1 <= stars <= 25000:
        raise ValueError("Stars: 1–25000")
    if not isinstance(caption, str) or len(caption.encode("utf-16-le")) // 2 > 1024:
        raise ValueError("Caption: max 1024 characters")
    if not isinstance(media, list) or not 1 <= len(media) <= 10:
        raise ValueError("Select 1–10 media items")
    for item in media:
        if not isinstance(item, dict) or set(item) != {"type", "media"} or item["type"] not in ("photo", "video"):
            raise ValueError("Only photos and videos")
        if not isinstance(item["media"], str) or not re.fullmatch(r"[A-Za-z0-9_-]{10,512}", item["media"]):
            raise ValueError("Use file_id from the publishing bot, not a URL")

def telegram(method, **payload):
    token = os.environ["PAID_MEDIA_BOT_TOKEN"]
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token):
        raise RuntimeError("Invalid bot token configuration")
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/{method}",
        json.dumps(payload).encode(), {"Content-Type": "application/json"})
    # No redirects or exception details containing token.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=20) as response:
            result = json.load(response)
        if result.get("ok") is True:
            return result["result"]
    except Exception:
        pass
    raise RuntimeError("Telegram API request failed")

def check_channel(api=telegram):
    expected = int(os.environ["PAID_MEDIA_CHANNEL_ID"])
    chat = api("getChat", chat_id=CHANNEL)
    if chat.get("type") != "channel" or chat.get("id") != expected or chat.get("username", "").lower() != CHANNEL[1:]:
        raise RuntimeError("Pilot channel identity mismatch")
    bot = api("getMe")
    member = api("getChatMember", chat_id=expected, user_id=bot["id"])
    if member.get("status") != "administrator" or member.get("can_post_messages") is not True:
        raise RuntimeError("Bot needs channel administrator posting permission")
    return expected

class Queue:
    def __init__(self, path):
        self.path = path
        with closing(self.connect()) as db, db:
            db.execute("""CREATE TABLE IF NOT EXISTS paid_posts(
                id TEXT PRIMARY KEY, owner INTEGER NOT NULL, stars INTEGER NOT NULL,
                media TEXT NOT NULL, caption TEXT NOT NULL, due REAL NOT NULL,
                status TEXT NOT NULL, message_id INTEGER, created REAL NOT NULL)""")
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db
    def create(self, owner, stars, media, caption, due):
        validate(stars, media, caption)
        if not time.time() - 60 <= due <= time.time() + 366 * 86400:
            raise ValueError("Invalid schedule")
        id = str(uuid.uuid4())
        with closing(self.connect()) as db, db:
            db.execute("INSERT INTO paid_posts VALUES(?,?,?,?,?,?,'scheduled',NULL,?)",
                       (id, owner, stars, json.dumps(media), caption, due, time.time()))
        return id
    def history(self, owner):
        with closing(self.connect()) as db:
            return [dict(row) for row in db.execute(
                "SELECT id,stars,caption,due,status,message_id,created FROM paid_posts WHERE owner=? ORDER BY created DESC LIMIT 100", (owner,))]
    def cancel(self, owner, id):
        with closing(self.connect()) as db, db:
            return db.execute("UPDATE paid_posts SET status='cancelled' WHERE id=? AND owner=? AND status='scheduled'", (id, owner)).rowcount == 1
    def run_one(self, owner, api=telegram, enabled=False):
        if not enabled:
            return False
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM paid_posts WHERE owner=? AND status='scheduled' AND due<=? ORDER BY due LIMIT 1", (owner, time.time())).fetchone()
            if not row:
                return False
            db.execute("UPDATE paid_posts SET status='sending' WHERE id=?", (row["id"],))
        status, message_id = "failed", None
        try:
            channel = check_channel(api)
        except Exception:
            pass
        else:
            # Once a send begins a network failure may mean Telegram accepted it.
            status = "unknown"
            try:
                result = api("sendPaidMedia", chat_id=channel, star_count=row["stars"],
                             media=json.loads(row["media"]), caption=row["caption"], payload=row["id"])
                message_id = result["message_id"]
                status = "published"
            except Exception:
                pass
        with closing(self.connect()) as db, db:
            db.execute("UPDATE paid_posts SET status=?,message_id=? WHERE id=?", (status, message_id, row["id"]))
        return True

def configured_queue():
    path = Path(os.environ.get("PAID_MEDIA_DB", "data/paid_media.sqlite3"))
    path.parent.mkdir(parents=True, exist_ok=True)
    return Queue(path)
