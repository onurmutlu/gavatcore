"""Customer-facing offers must use the same price as a Stars invoice."""

import asyncio
from pathlib import Path

from apis.miniapp_api import get_public_catalog
from core.growth_campaign import ANNOUNCEMENTS, CREATIVES
from core.product_catalog import STARS_PRICING, stars_label


def test_public_catalog_matches_invoice_prices():
    catalog = asyncio.run(get_public_catalog())
    assert catalog["currency"] == "XTR"
    assert catalog["automatic_renewal"] is False
    assert catalog["plans"] == {key: value for key, value in STARS_PRICING.items() if key != "intro_week"}
    assert catalog["plans"] is not STARS_PRICING


def test_campaign_and_announcements_match_catalog():
    assert stars_label("bot_subscription") in CREATIVES["time_v1"]
    assert stars_label("gpt_addon") in CREATIVES["ai_v1"]
    assert "7 gün ücretsiz" in CREATIVES["trial_v1"]
    assert stars_label("intro_week") not in CREATIVES["trial_v1"]
    assert len(ANNOUNCEMENTS) == 3
    assert all("https://t.me/GawatBabaBot?start=pricing" in item["text"] for item in ANNOUNCEMENTS)
    assert "ChatGPT şu anda etkin değildir" in ANNOUNCEMENTS[2]["text"]


def test_miniapp_has_no_unverified_previous_price_claims():
    html = (Path(__file__).resolve().parents[1] / "web/miniapp/index.html").read_text()
    assert "Önceki fiyat:" not in html
    assert 'data-catalog-price="bot_subscription"' in html
    assert 'data-catalog-price="gpt_addon"' in html
    assert 'data-catalog-price="intro_week"' not in html
