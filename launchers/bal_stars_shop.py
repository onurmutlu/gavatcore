#!/usr/bin/env python3
"""
🍯 Bal — Telegram Stars mağaza botu
===================================

Stars ödemeleri yalnızca BotFather botlarıyla alınabilir; @balkutusuu hesabı
satış yapamaz. Bu betik Bal'a ait ayrı mağaza botunu çalıştırır ve Baron'un
StarsShop altyapısını (fatura, ödeme doğrulama, teslim, iade kaydı) kullanır.

Gerekenler:
    .env                 → BAL_SHOP_BOT_TOKEN=<BotFather token>
    config/bal_shop.json → shop_username, ürünlerin "stars" fiyatları,
                           VIP davet bağlantısı, sales_enabled=true

Çalıştırma:
    .venv/bin/python launchers/bal_stars_shop.py
"""
import asyncio
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any, Dict

import aiohttp
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from services.telegram.baron_campaign import StarsShop, Store  # noqa: E402

def _slug(argv: list) -> str:
    """`--slug <ad>`: config/<ad>_shop.json, data/<ad>_shop.sqlite3 ve <AD>_SHOP_BOT_TOKEN kullanılır."""
    if "--slug" in argv and argv.index("--slug") + 1 < len(argv):
        slug = argv[argv.index("--slug") + 1]
        if slug.replace("_", "").isalnum() and slug.islower():
            return slug
        raise SystemExit("--slug yalnızca küçük harf, rakam ve _ içerebilir")
    return "bal"


SLUG = _slug(sys.argv)
CONFIG = ROOT / f"config/{SLUG}_shop.json"
DB = ROOT / f"data/{SLUG}_shop.sqlite3"
TOKEN_ENV = f"{SLUG.upper()}_SHOP_BOT_TOKEN"


def load_shop_config(path: Path = CONFIG) -> Dict[str, Any]:
    config: Dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    for key, product in config["products"].items():
        if not 1 <= len(product["title"]) <= 32 or not 1 <= len(product["description"]) <= 255:
            raise ValueError(f"{key}: ürün başlığı (1-32) veya açıklaması (1-255) geçersiz")
        if not 1 <= len(product["content"]) <= 4096:
            raise ValueError(f"{key}: teslim metni 1-4096 karakter olmalı")
        if config["sales_enabled"]:
            if not isinstance(product.get("stars"), int) or product["stars"] < 1:
                raise ValueError(f"{key}: satış açıkken geçerli bir Stars fiyatı gerekli")
            if "VIP_KOVAN_DAVET_LINKI" in product["content"]:
                raise ValueError(f"{key}: VIP davet bağlantısı henüz girilmemiş")
    if config["sales_enabled"] and (not config["products"] or not config["support"]):
        raise ValueError("Satış için ürün ve destek iletişimi gerekli")
    return config


async def main() -> None:
    load_dotenv(ROOT / ".env")
    config = load_shop_config()
    token = os.getenv(TOKEN_ENV)
    if not token:
        raise SystemExit(f".env içinde {TOKEN_ENV} gerekli (BotFather'dan alınır)")
    if not config["shop_username"]:
        raise SystemExit(f"config/{SLUG}_shop.json içinde shop_username gerekli")
    store = Store(DB)
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=40)) as session:
        async def api(method: str, **payload: Any) -> Any:
            async with session.post(f"https://api.telegram.org/bot{token}/{method}", json=payload) as response:
                result = await response.json()
            if not result.get("ok"):
                delay = result.get("parameters", {}).get("retry_after", 0)
                if delay:
                    await asyncio.sleep(delay)
                raise RuntimeError(f"Telegram {method} başarısız ({result.get('error_code')})")
            return result["result"]

        me = await api("getMe")
        if me["username"].lower() != config["shop_username"].lstrip("@").lower():
            raise SystemExit(f"Token, {SLUG}_shop.json'daki mağaza botuna ait değil")
        if (await api("getWebhookInfo")).get("url"):
            raise SystemExit("Botta webhook etkin; polling başlatılamaz")
        shop = StarsShop(api, config, store)
        row = store.db.execute("SELECT value FROM state WHERE key='offset'").fetchone()
        offset = row[0] if row else 0
        logging.info("Bal Stars mağazası hazır: @%s (satış=%s)", me["username"], config["sales_enabled"])
        while True:
            try:
                updates = await api("getUpdates", offset=offset, timeout=25,
                                    allowed_updates=["message", "pre_checkout_query"])
                for update in updates:
                    await shop.update(update)
                    offset = update["update_id"] + 1
                    with store.db:
                        store.db.execute("INSERT OR REPLACE INTO state VALUES('offset',?)", (offset,))
            except Exception as exc:
                # İstek URL'si token içerdiği için loglanmaz.
                logging.error("Stars işlemi tamamlanamadı: %s; yeniden denenecek", type(exc).__name__)
                await asyncio.sleep(5)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    asyncio.run(main())
