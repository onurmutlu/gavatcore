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
MAX_UPLOAD = 20 * 1024 * 1024
MAX_ALBUM = 40 * 1024 * 1024
MAX_LIBRARY = 250 * 1024 * 1024
UPLOAD_ID = re.compile(r"upload:[0-9a-f]{32}")

def media_format(data):
    if data.startswith(b"\xff\xd8\xff"):
        return "photo", "image/jpeg", "jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "photo", "image/png", "png"
    if len(data) >= 12 and data[4:8] == b"ftyp":
        return "video", "video/mp4", "mp4"
    raise ValueError("Only JPEG, PNG or MP4 files are supported")

def multipart(payload, files):
    boundary = uuid.uuid4().hex
    parts = []
    for key, value in payload.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n'.encode())
        parts.append((value if isinstance(value, str) else json.dumps(value)).encode() + b"\r\n")
    for key, (data, mime, ext) in files.items():
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"; filename="{key}.{ext}"\r\nContent-Type: {mime}\r\n\r\n'.encode())
        parts.extend((data, b"\r\n"))
    parts.append(f"--{boundary}--\r\n".encode())
    return b"".join(parts), "multipart/form-data; boundary=" + boundary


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
        if not isinstance(item["media"], str) or not (re.fullmatch(r"[A-Za-z0-9_-]{10,512}", item["media"]) or UPLOAD_ID.fullmatch(item["media"])):
            raise ValueError("Use file_id from the publishing bot, not a URL")

def telegram(method, *, files=None, **payload):
    token = os.environ["PAID_MEDIA_BOT_TOKEN"]
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", token):
        raise RuntimeError("Invalid bot token configuration")
    body, content_type = multipart(payload, files) if files else (json.dumps(payload).encode(), "application/json")
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/{method}",
        body, {"Content-Type": content_type})
    # No redirects or exception details containing token.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None
    try:
        with urllib.request.build_opener(NoRedirect()).open(request, timeout=120 if files else 20) as response:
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
            db.execute("""CREATE TABLE IF NOT EXISTS paid_uploads(
                id TEXT PRIMARY KEY, owner INTEGER NOT NULL, kind TEXT NOT NULL,
                mime TEXT NOT NULL, ext TEXT NOT NULL, size INTEGER NOT NULL,
                data BLOB NOT NULL, created REAL NOT NULL)""")
            db.execute("BEGIN IMMEDIATE")
            legacy = not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='paid_requests'").fetchone()
            db.execute("""CREATE TABLE IF NOT EXISTS paid_requests(
                owner INTEGER NOT NULL, request_id TEXT NOT NULL, post_id TEXT NOT NULL,
                PRIMARY KEY(owner,request_id))""")
            if legacy:
                db.execute("UPDATE paid_posts SET status='draft' WHERE status='scheduled'")
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db
    def upload(self, owner, data):
        kind, mime, ext = media_format(data)
        if len(data) > (10 * 1024 * 1024 if kind == "photo" else MAX_UPLOAD):
            raise ValueError("File exceeds pilot limit")
        id = "upload:" + uuid.uuid4().hex
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            total = db.execute("SELECT COALESCE(SUM(size),0) FROM paid_uploads WHERE owner=?", (owner,)).fetchone()[0]
            if total + len(data) > MAX_LIBRARY:
                raise ValueError("Library storage limit reached")
            db.execute("INSERT INTO paid_uploads VALUES(?,?,?,?,?,?,?,?)",
                       (id, owner, kind, mime, ext, len(data), data, time.time()))
        return {"id": id, "kind": kind, "size": len(data)}

    def library(self, owner):
        with closing(self.connect()) as db:
            return [dict(r) for r in db.execute("SELECT id,kind,size,created FROM paid_uploads WHERE owner=? ORDER BY created DESC", (owner,))]

    def delete_upload(self, owner, id):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            # Keep media used by pending or ambiguous sends for reconciliation.
            rows = db.execute("SELECT media FROM paid_posts WHERE owner=? AND status IN ('draft','scheduled','sending','unknown')", (owner,))
            if any(any(m["media"] == id for m in json.loads(r["media"])) for r in rows):
                return False
            return db.execute("DELETE FROM paid_uploads WHERE id=? AND owner=?", (id, owner)).rowcount == 1

    def _uploads(self, db, owner, media, *, include_data=False):
        total, files, result = 0, {}, []
        for n, item in enumerate(media):
            ref = item["media"]
            if UPLOAD_ID.fullmatch(ref):
                cols = "kind,mime,ext,size,data" if include_data else "kind,mime,ext,size"
                row = db.execute(f"SELECT {cols} FROM paid_uploads WHERE owner=? AND id=?", (owner, ref)).fetchone()
                if not row or row["kind"] != item["type"]:
                    raise ValueError("Upload unavailable or media type mismatch")
                total += row["size"]
                if total > MAX_ALBUM:
                    raise ValueError("Album exceeds 40 MiB upload limit")
                if include_data:
                    name = f"file{n}"
                    files[name] = (row["data"], row["mime"], row["ext"])
                    result.append({"type": item["type"], "media": "attach://" + name})
            else:
                result.append(item)
        return result, files

    def create(self, owner, stars, media, caption, due, *, draft=False, request_id=None):
        validate(stars, media, caption)
        if not time.time() - 60 <= due <= time.time() + 366 * 86400:
            raise ValueError("Invalid schedule")
        id = str(uuid.uuid4())
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if request_id:
                previous = db.execute("SELECT p.* FROM paid_requests r JOIN paid_posts p ON p.id=r.post_id WHERE r.owner=? AND r.request_id=?", (owner, request_id)).fetchone()
                if previous:
                    if (previous["stars"], json.loads(previous["media"]), previous["caption"]) != (stars, media, caption):
                        raise ValueError("Request ID already used for a different draft")
                    return previous["id"]
            self._uploads(db, owner, media)
            db.execute("INSERT INTO paid_posts VALUES(?,?,?,?,?,?,?,NULL,?)",
                       (id, owner, stars, json.dumps(media), caption, due, "draft" if draft else "scheduled", time.time()))
            if request_id:
                db.execute("INSERT INTO paid_requests VALUES(?,?,?)", (owner, request_id, id))
        return id
    def approve(self, owner, id, due):
        if not time.time() - 60 <= due <= time.time() + 366 * 86400:
            raise ValueError("Invalid schedule")
        with closing(self.connect()) as db, db:
            return db.execute("UPDATE paid_posts SET status='scheduled',due=? WHERE id=? AND owner=? AND status='draft'", (due, id, owner)).rowcount == 1

    def get_status(self, owner, id):
        with closing(self.connect()) as db:
            row = db.execute("SELECT status FROM paid_posts WHERE owner=? AND id=?", (owner,id)).fetchone()
            return row["status"] if row else None

    def history(self, owner):
        with closing(self.connect()) as db:
            return [dict(row) for row in db.execute(
                "SELECT id,stars,caption,due,status,message_id,created FROM paid_posts WHERE owner=? ORDER BY created DESC LIMIT 100", (owner,))]
    def cancel(self, owner, id):
        with closing(self.connect()) as db, db:
            return db.execute("UPDATE paid_posts SET status='cancelled' WHERE id=? AND owner=? AND status IN ('draft','scheduled')", (id, owner)).rowcount == 1
    def run_one(self, owner, api=telegram, enabled=False):
        if not enabled:
            return False
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            # Expired appointments cannot burst onto a channel after downtime.
            db.execute("UPDATE paid_posts SET status='draft' WHERE owner=? AND status='scheduled' AND due<?", (owner,time.time()-300))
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
                with closing(self.connect()) as db:
                    media, files = self._uploads(db, owner, json.loads(row["media"]), include_data=True)
                result = api("sendPaidMedia", chat_id=channel, star_count=row["stars"],
                             media=media, caption=row["caption"], payload=row["id"],
                             **({"files": files} if files else {}))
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
