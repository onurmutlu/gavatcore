"""Single source of truth for customer-facing Telegram Stars license prices.

These are one-time purchases that extend access; they are not recurring
Telegram subscriptions. Keep the keys stable because payment intents store them.
"""

from __future__ import annotations

from typing import Dict, TypedDict


class PricingPlan(TypedDict):
    title: str
    description: str
    amount: int
    days: int


STARS_PRICING: Dict[str, PricingPlan] = {
    "intro_week": {
        "title": "GavatCore Başlangıç · 7 Gün",
        "description": "Tek seferlik 7 gün bot erişimi, en fazla 3 grup ve 200 Grok AI çağrısı. Otomatik yenileme yok.",
        "amount": 300,
        "days": 7,
    },
    "bot_subscription": {
        "title": "GavatCore Bot Lisansı (30 Gün)",
        "description": "Bağlı bot oturumu ve gelen özel mesaj otomasyonu için 30 günlük lisans.",
        "amount": 2990,
        "days": 30,
    },
    "gpt_addon": {
        "title": "Grok AI Profesyonel (30 Gün)",
        "description": "Seçili botta gelen özel mesajlara Grok destekli yanıtlar; ChatGPT şu anda etkin değil.",
        "amount": 14990,
        "days": 30,
    },
}


def stars_label(item_type: str) -> str:
    """Format a catalog price for Turkish customer-facing copy."""
    return f"{STARS_PRICING[item_type]['amount']:,}".replace(",", ".") + " ⭐"


def public_catalog() -> dict:
    return {
        "currency": "XTR",
        "automatic_renewal": False,
        # Keep the retired starter-week price internally for already-issued
        # invoices, but do not advertise it as a new purchasable plan.
        "plans": {key: dict(value) for key, value in STARS_PRICING.items() if key != "intro_week"},
    }
