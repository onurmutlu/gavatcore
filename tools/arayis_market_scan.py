#!/usr/bin/env python3
"""
🔍 Arayış grupları pazar taraması (yalnızca okuma)
==================================================

Üye olunan arayış/tanışma/sohbet gruplarının büyüklüğünü, aktivitesini, reklam
yoğunluğunu ve mesajlarda geçen fiyatları ölçer.

Gizlilik: hiçbir kullanıcı kimliği, kullanıcı adı veya mesaj metni kaydedilmez.
Yalnızca grup düzeyinde toplam sayılar ve fiyat dağılımı yazılır. Gruplara mesaj
gönderilmez, kimseye DM atılmaz, hiçbir gruba katılınmaz/çıkılmaz.

Kullanım (Mac'te, proje klasöründe):
    .venv/bin/python tools/arayis_market_scan.py                 # Baron oturumu, son 7 gün
    .venv/bin/python tools/arayis_market_scan.py --days 3 --max-messages 300
    .venv/bin/python tools/arayis_market_scan.py --session sessions/_905377723841   # Bal oturumu

Botları durdurmadan taramak için ayrı bir tarama oturumu kullanın (aynı hesap,
ikinci giriş). İlk seferde --phone ile bir kez giriş yapılır, sonra kod gerekmez:
    .venv/bin/python tools/arayis_market_scan.py --session sessions/_905325566496_scan --phone +905325566496
Çalışan bir botun oturumu seçilirse betik kilidi alamaz ve başlamaz.

Çıktı: reports/arayis_market_scan_<tarih>.json ve .csv
"""

import argparse
import asyncio
import csv
import json
import re
import statistics
import sys
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

TERMS = ("arayis", "tanisma", "eslesme", "sohbet", "dating")
DEFAULT_SESSION = "sessions/_905325566496"  # Baron: arayış gruplarına üye olan hesap
GROUPS_FILE = ROOT / "data/runtime/baron_joined_groups.json"

LINK_RE = re.compile(r"(https?://|t\.me/|telegram\.me/)", re.I)
MENTION_RE = re.compile(r"(?<!\w)@[A-Za-z][A-Za-z0-9_]{3,}")
# 250₺ · 250 tl · 250 TL · ₺250 · 100 stars · 100⭐ · 100 yıldız
PRICE_RE = re.compile(
    r"(?:(?P<a>\d{2,6})(?:[.,]\d{3})?\s*(?P<cur>₺|tl\b|lira|⭐|stars?\b|yildiz|yıldız))"
    r"|(?:(?P<cur2>₺)\s*(?P<b>\d{2,6}))",
    re.I,
)


def normalize(text: str) -> str:
    text = "".join(c for c in unicodedata.normalize("NFKD", text or "") if not unicodedata.combining(c))
    return text.casefold().replace("ı", "i")


def is_arayis(title: str, username: Optional[str] = "") -> bool:
    n = normalize(f"{title} {username or ''}")
    return any(t in n for t in TERMS)


def extract_prices(text: str) -> List[Dict[str, Any]]:
    out = []
    for m in PRICE_RE.finditer(text or ""):
        amount = m.group("a") or m.group("b")
        cur = normalize(m.group("cur") or m.group("cur2") or "")
        if not amount:
            continue
        kind = "stars" if cur in ("⭐", "star", "stars", "yildiz") else "try"
        value = int(amount)
        if kind == "try" and not 10 <= value <= 100000:
            continue
        if kind == "stars" and not 1 <= value <= 100000:
            continue
        out.append({"currency": kind, "amount": value})
    return out


def summarize_messages(messages: Iterable[Dict[str, Any]], days: int) -> Dict[str, Any]:
    """messages: {sender: hashable|None, text: str, views: int|None, is_reply: bool} — kimlik yalnızca bellekte sayılır."""
    total = links = mentions = with_price = replies = 0
    senders: set = set()
    views: List[int] = []
    prices: Dict[str, List[int]] = {"try": [], "stars": []}
    for msg in messages:
        total += 1
        text = msg.get("text") or ""
        if msg.get("sender") is not None:
            senders.add(msg["sender"])
        if LINK_RE.search(text):
            links += 1
        if MENTION_RE.search(text):
            mentions += 1
        if msg.get("is_reply"):
            replies += 1
        if msg.get("views"):
            views.append(int(msg["views"]))
        found = extract_prices(text)
        if found:
            with_price += 1
            for p in found:
                prices[p["currency"]].append(p["amount"])

    def pct(x: int) -> float:
        return round(100 * x / total, 1) if total else 0.0

    def dist(vals: List[int]) -> Optional[Dict[str, Any]]:
        if not vals:
            return None
        vals = sorted(vals)
        q = statistics.quantiles(vals, n=4) if len(vals) >= 4 else [vals[0], statistics.median(vals), vals[-1]]
        return {"count": len(vals), "min": vals[0], "p25": round(q[0]), "median": round(statistics.median(vals)),
                "p75": round(q[-1]), "max": vals[-1]}

    return {
        "messages": total,
        "messages_per_day": round(total / days, 1) if days else total,
        "unique_posters": len(senders),
        "reply_share_pct": pct(replies),
        "link_share_pct": pct(links),
        "mention_share_pct": pct(mentions),
        "price_share_pct": pct(with_price),
        "avg_views": round(statistics.mean(views)) if views else None,
        "prices_try": dist(prices["try"]),
        "prices_stars": dist(prices["stars"]),
    }


def overall(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    ok = [r for r in rows if r.get("status") == "ok"]
    members = [r["members"] for r in ok if r.get("members")]
    return {
        "groups_scanned": len(ok),
        "groups_failed": len(rows) - len(ok),
        "total_members": sum(members),
        "median_members": round(statistics.median(members)) if members else None,
        "total_messages": sum(r["messages"] for r in ok),
        "median_messages_per_day": round(statistics.median([r["messages_per_day"] for r in ok]), 1) if ok else None,
        "median_link_share_pct": round(statistics.median([r["link_share_pct"] for r in ok]), 1) if ok else None,
        "median_price_share_pct": round(statistics.median([r["price_share_pct"] for r in ok]), 1) if ok else None,
    }


def _session_lock(session: str):
    import importlib.util
    spec = importlib.util.spec_from_file_location("bot_supervisor", ROOT / "launchers/bot_supervisor.py")
    mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod.SessionLock(session)


async def scan(session: str, days: int, max_messages: int, pause: float, phone: Optional[str] = None) -> Dict[str, Any]:
    from telethon import TelegramClient
    from telethon.errors import FloodWaitError
    from telethon.tl.functions.channels import GetFullChannelRequest
    from telethon.tl.types import Channel

    from config import TELEGRAM_API_HASH, TELEGRAM_API_ID

    lock = _session_lock(session)
    if not lock.acquire():
        raise SystemExit(f"{session} şu an bir bot tarafından kullanılıyor. Ayrı tarama oturumu kullanın (bkz. --help).")
    client = TelegramClient(str(ROOT / session), TELEGRAM_API_ID, TELEGRAM_API_HASH)
    await client.connect()
    if not await client.is_user_authorized():
        if not phone:
            raise SystemExit(f"Oturum yetkili değil: {session}. İlk giriş için --phone ekleyin.")
        await client.start(phone=phone)  # kod ve varsa 2FA terminalde sorulur
    since = datetime.now(timezone.utc) - timedelta(days=days)
    rows: List[Dict[str, Any]] = []
    try:
        dialogs = [d async for d in client.iter_dialogs() if d.is_group and is_arayis(d.name, getattr(d.entity, "username", None))]
        print(f"🔍 {len(dialogs)} arayış/sohbet grubu taranacak (son {days} gün, grup başına en fazla {max_messages} mesaj)")
        for i, d in enumerate(dialogs, 1):
            ent = d.entity
            row: Dict[str, Any] = {"chat_id": d.id, "title": d.name, "username": getattr(ent, "username", None) or ""}
            try:
                members = getattr(ent, "participants_count", None)
                if isinstance(ent, Channel):
                    full = await client(GetFullChannelRequest(ent))
                    members = full.full_chat.participants_count
                row["members"] = members
                msgs = []
                async for m in client.iter_messages(ent, limit=max_messages):
                    if m.date < since:
                        break
                    msgs.append({"sender": m.sender_id, "text": m.message or "", "views": m.views,
                                 "is_reply": bool(m.reply_to)})
                row["truncated"] = len(msgs) >= max_messages
                row.update(summarize_messages(msgs, days))
                row["status"] = "ok"
                del msgs  # kimlikler ve metinler bellekte bile tutulmaz
            except FloodWaitError as e:
                print(f"⏳ FloodWait {e.seconds} sn")
                await asyncio.sleep(e.seconds + 5)
                row["status"] = f"floodwait_{e.seconds}"
            except Exception as e:
                row["status"] = type(e).__name__
            rows.append(row)
            print(f"  [{i}/{len(dialogs)}] {d.name[:40]:40} üye={row.get('members')} mesaj/gün={row.get('messages_per_day')} durum={row['status']}")
            await asyncio.sleep(pause)
    finally:
        await client.disconnect()
        lock.release()
    return {"scanned_at": datetime.now().isoformat(timespec="seconds"), "days": days,
            "max_messages": max_messages, "session": Path(session).name, "summary": overall(rows), "groups": rows}


def write_outputs(result: Dict[str, Any], out_dir: Path) -> List[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = time.strftime("%Y%m%d_%H%M")
    jpath = out_dir / f"arayis_market_scan_{stamp}.json"
    cpath = out_dir / f"arayis_market_scan_{stamp}.csv"
    jpath.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    cols = ["title", "username", "members", "messages_per_day", "unique_posters", "reply_share_pct",
            "link_share_pct", "mention_share_pct", "price_share_pct", "avg_views", "status"]
    with cpath.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in sorted(result["groups"], key=lambda r: r.get("members") or 0, reverse=True):
            w.writerow(r)
    return [jpath, cpath]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--session", default=DEFAULT_SESSION)
    ap.add_argument("--phone", help="oturum yetkili değilse bu numarayla giriş yap (ilk sefer)")
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--max-messages", type=int, default=500)
    ap.add_argument("--pause", type=float, default=2.0, help="gruplar arası bekleme (sn)")
    ap.add_argument("--out", default=str(ROOT / "reports"))
    args = ap.parse_args()
    result = asyncio.run(scan(args.session, args.days, args.max_messages, args.pause, args.phone))
    for p in write_outputs(result, Path(args.out)):
        print(f"💾 {p}")
    print(json.dumps(result["summary"], ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
