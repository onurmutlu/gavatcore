"""Pazar taraması hesaplama testleri (Telegram'a bağlanmaz)."""
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("scan", ROOT / "tools/arayis_market_scan.py")
scan = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scan)


def test_is_arayis_handles_fancy_fonts():
    assert scan.is_arayis("𝔸ℝ𝔸𝕐𝕀Ş SOHBET")
    assert scan.is_arayis("ARAYIŞ TANIŞMA")
    assert not scan.is_arayis("Kripto Sinyal")


def test_extract_prices():
    got = scan.extract_prices("Görüntülü 400₺, sesli 250 TL, VIP 100 stars, özel ₺150, saat 23:00")
    assert {(p["currency"], p["amount"]) for p in got} == {("try", 400), ("try", 250), ("stars", 100), ("try", 150)}
    assert scan.extract_prices("05551234567 ara") == []


def test_summary_keeps_no_identities_or_text():
    msgs = [
        {"sender": 1, "text": "selam", "views": None, "is_reply": False},
        {"sender": 2, "text": "VIP 300₺ t.me/xyz @satici_kiz", "views": 50, "is_reply": False},
        {"sender": 1, "text": "nasılsın", "views": None, "is_reply": True},
        {"sender": None, "text": "100 yıldız", "views": 30, "is_reply": False},
    ]
    s = scan.summarize_messages(msgs, days=2)
    assert s["messages"] == 4 and s["messages_per_day"] == 2.0 and s["unique_posters"] == 2
    assert s["link_share_pct"] == 25.0 and s["mention_share_pct"] == 25.0
    assert s["price_share_pct"] == 50.0 and s["reply_share_pct"] == 25.0 and s["avg_views"] == 40
    assert s["prices_try"]["median"] == 300 and s["prices_stars"]["median"] == 100
    dumped = json.dumps(s, ensure_ascii=False)
    assert "selam" not in dumped and "satici_kiz" not in dumped


def test_overall_and_outputs(tmp_path):
    rows = [
        {"status": "ok", "title": "A", "members": 1000, "messages": 70, "messages_per_day": 10, "link_share_pct": 20, "price_share_pct": 5},
        {"status": "ok", "title": "B", "members": 3000, "messages": 140, "messages_per_day": 20, "link_share_pct": 40, "price_share_pct": 15},
        {"status": "ChatAdminRequiredError", "title": "C"},
    ]
    o = scan.overall(rows)
    assert o["groups_scanned"] == 2 and o["groups_failed"] == 1 and o["total_members"] == 4000
    assert o["median_members"] == 2000 and o["median_link_share_pct"] == 30
    paths = scan.write_outputs({"summary": o, "groups": rows}, tmp_path)
    assert all(p.exists() for p in paths)
    assert paths[1].read_text(encoding="utf-8").splitlines()[1].startswith("B,")
