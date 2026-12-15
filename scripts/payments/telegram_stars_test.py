#!/usr/bin/env python3
"""Run a real XTR checkout in Telegram's separate test environment.

Requires a test-server bot and payer. Never uses the production bot token or DB.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import os
import secrets
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

TEST_DB = ROOT / "data" / "runtime" / "telegram_stars_test.sqlite"


def _repo_module(name: str, path: Path) -> Any:
    """Load only the payment modules, avoiding core package startup side effects."""
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Modül yüklenemedi: {path.name}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


STARS_PRICING = _repo_module("gavatcore_test_catalog", ROOT / "core" / "product_catalog.py").STARS_PRICING
TenantDatabase = _repo_module("gavatcore_test_tenants", ROOT / "core" / "tenant_models.py").TenantDatabase


class TestBotAPI:
    def __init__(self, token: str, client: httpx.AsyncClient) -> None:
        self.token = token
        self.client = client

    async def call(self, method: str, payload: dict[str, Any] | None = None) -> Any:
        # Telegram's test API uses /bot<TOKEN>/test/METHOD, not the live route.
        url = f"https://api.telegram.org/bot{self.token}/test/{method}"
        response = await self.client.post(url, json=payload or {}, timeout=25.0)
        response.raise_for_status()
        result = response.json()
        if not result.get("ok"):
            raise RuntimeError(f"Telegram test API {method}: {result.get('description', 'unknown error')}")
        return result["result"]


def test_token() -> str:
    load_dotenv(ROOT / ".env")
    token = os.getenv("TELEGRAM_TEST_BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("TELEGRAM_TEST_BOT_TOKEN eksik; test ortamında ayrı bot oluşturun.")
    if token in {os.getenv("ADMIN_BOT_TOKEN"), os.getenv("BOT_TOKEN")}:
        raise RuntimeError("Test bot token'ı canlı bot token'ı ile aynı olamaz.")
    return token


async def prepare_invoice(db: TenantDatabase, payer_id: int, api: TestBotAPI) -> tuple[str, str, int]:
    """Create a test-only tenant, pending intent and official Telegram test invoice."""
    await db.initialize()
    tenant = await db.get_or_create_tenant(payer_id, first_name="Telegram Test Payer")
    with sqlite3.connect(db.db_path) as connection:
        row = connection.execute(
            "SELECT id FROM tenant_bots WHERE tenant_id=? AND phone=?",
            (tenant["id"], f"test-payer-{payer_id}"),
        ).fetchone()
        if row:
            bot_id = int(row[0])
        else:
            bot_id = int(connection.execute(
                "INSERT INTO tenant_bots(tenant_id,phone,bot_name) VALUES(?,?,?)",
                (tenant["id"], f"test-payer-{payer_id}", "Stars test hesabı"),
            ).lastrowid)

    plan = STARS_PRICING["bot_subscription"]
    payload = json.dumps({
        "tenant_id": tenant["id"], "bot_id": bot_id,
        "item_type": "bot_subscription", "nonce": secrets.token_hex(8),
    })
    await db.record_payment_intent(
        int(tenant["id"]), bot_id, "bot_subscription", int(plan["amount"]),
        payload, payer_telegram_id=payer_id,
    )
    link = await api.call("createInvoiceLink", {
        "title": plan["title"], "description": plan["description"],
        "payload": payload, "currency": "XTR",
        "prices": [{"label": plan["title"], "amount": plan["amount"]}],
    })
    return str(link), payload, bot_id


async def handle_payment_update(
    db: TenantDatabase, api: TestBotAPI, update: dict[str, Any],
    expected_payload: str, payer_id: int,
) -> bool:
    query = update.get("pre_checkout_query")
    if query and query.get("invoice_payload") == expected_payload:
        valid = await db.validate_stars_checkout(
            expected_payload, int(query["from"]["id"]),
            query.get("currency", ""), int(query.get("total_amount", 0)),
        )
        await api.call("answerPreCheckoutQuery", {
            "pre_checkout_query_id": query["id"], "ok": valid,
            **({"error_message": "Fatura veya ödeyen eşleşmiyor."} if not valid else {}),
        })
        print("Ön ödeme:", "onaylandı" if valid else "reddedildi", flush=True)
        return False

    message = update.get("message") or {}
    payment = message.get("successful_payment") or {}
    if payment.get("invoice_payload") != expected_payload:
        return False
    sender_id = int((message.get("from") or {}).get("id", 0))
    applied = await db.apply_successful_payment(
        expected_payload, payment.get("telegram_payment_charge_id", ""),
        provider_payment_charge_id=payment.get("provider_payment_charge_id"),
        payer_telegram_id=sender_id, currency=payment.get("currency"),
        total_amount=payment.get("total_amount"),
    )
    if not applied or sender_id != payer_id:
        raise RuntimeError("Başarılı ödeme bildirimi lisansa uygulanamadı.")
    print("Başarılı ödeme alındı; lisans kaydı doğrulandı.", flush=True)
    return True


async def run(payer_id: int, timeout_seconds: int) -> int:
    token = test_token()
    if payer_id <= 0:
        raise RuntimeError("TELEGRAM_TEST_PAYER_ID pozitif test hesabı ID'si olmalı.")
    TEST_DB.parent.mkdir(parents=True, exist_ok=True)
    db = TenantDatabase(str(TEST_DB))
    async with httpx.AsyncClient() as client:
        api = TestBotAPI(token, client)
        bot = await api.call("getMe")
        print(f"Test botu: @{bot['username']}", flush=True)
        # Ignore old updates from this dedicated test bot, then watch only this invoice.
        old = await api.call("getUpdates", {"timeout": 0, "allowed_updates": ["pre_checkout_query", "message"]})
        offset = max((item["update_id"] for item in old), default=-1) + 1
        link, payload, bot_id = await prepare_invoice(db, payer_id, api)
        print(f"Test hesabında açılacak XTR fatura: {link}", flush=True)
        deadline = time.monotonic() + timeout_seconds
        while time.monotonic() < deadline:
            updates = await api.call("getUpdates", {
                "offset": offset, "timeout": min(20, max(1, int(deadline - time.monotonic()))),
                "allowed_updates": ["pre_checkout_query", "message"],
            })
            for update in updates:
                offset = max(offset, int(update["update_id"]) + 1)
                if await handle_payment_update(db, api, update, payload, payer_id):
                    with sqlite3.connect(db.db_path) as connection:
                        expiry = connection.execute(
                            "SELECT bot_sub_expires_at FROM tenant_bots WHERE id=?", (bot_id,),
                        ).fetchone()[0]
                    if not expiry:
                        raise RuntimeError("Ödeme alındı ama lisans bitiş tarihi boş.")
                    print(f"Test lisansı bitişi: {expiry}", flush=True)
                    return 0
        print("Süre doldu: başarılı ödeme alınmadı; test doğrulanmış sayılmaz.", flush=True)
        return 1


def main() -> int:
    load_dotenv(ROOT / ".env")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--payer-id", type=int, default=int(os.getenv("TELEGRAM_TEST_PAYER_ID", "0")))
    parser.add_argument("--timeout", type=int, default=300, help="Ödeme bekleme süresi, saniye")
    args = parser.parse_args()
    if not 30 <= args.timeout <= 1800:
        parser.error("--timeout 30 ile 1800 arasında olmalı")
    try:
        return asyncio.run(run(args.payer_id, args.timeout))
    except (RuntimeError, httpx.HTTPError) as exc:
        # Never print request URLs: they contain the bot token.
        print(f"Test çalışmadı: {str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
