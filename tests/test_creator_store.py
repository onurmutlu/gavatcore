import aiosqlite
import httpx
import pytest
from fastapi import HTTPException

from core.tenant_models import TenantDatabase
from services.telegram.creator_store import CreatorStoreService
import services.telegram.creator_store as store_module


async def make_seller(db, telegram_id=6001):
    tenant = await db.get_or_create_tenant(telegram_id)
    account = await db.get_or_create_account(tenant["id"], telegram_id, "Creator", "business")
    store = await db.save_creator_store(
        tenant["id"], account["id"], f"stable-{telegram_id}", "Creator Shop", "Shop", True,
        support_contact="test-support@example.invalid", refund_policy="Test policy only.",
        terms_policy="Test terms only.",
    )
    return tenant, account, store


async def make_product(db, tenant, account, store, *, product_type="digital", price=125,
                       text="digital payload", files=None, channel=-100123, days=30, stock=None):
    return await db.save_creator_store_product(
        tenant_id=tenant["id"], account_id=account["id"], product_id=None,
        title="Product", description="Description", product_type=product_type,
        stars_price=price, delivery_text=text if product_type == "digital" else "",
        file_paths=files or [], vip_channel_id=channel if product_type == "vip" else None,
        vip_duration_days=days if product_type == "vip" else None, is_active=True, stock_quantity=stock,
    )


def mock_identity(service, account_id):
    async def identity(requested_account_id):
        assert int(requested_account_id) == int(account_id)
        return {"token": "seller-token", "bot_id": 801, "account": {"id": account_id}}
    service.secretary.identity = identity


@pytest.mark.asyncio
async def test_public_store_isolated_and_serialized_without_private_paths(tmp_path):
    db = TenantDatabase(str(tmp_path / "shop.db"))
    await db.initialize()
    tenant1, account1, store1 = await make_seller(db, 6101)
    _, account2, _ = await make_seller(db, 6102)
    product1 = await make_product(db, tenant1, account1, store1, files=["data/creator_uploads/private/file.pdf"])
    tenant2 = await db.get_or_create_tenant(6102)
    await make_product(db, tenant2, account2, await db.get_store_for_account(tenant2["id"], account2["id"]))

    public = await CreatorStoreService(db).public_store(store1["slug"])
    assert [item["product_id"] for item in public["products"]] == [product1]
    serialized = str(public)
    for private in ("delivery_file_paths", "storage_path", "tenant_id", "account_id", "private/file.pdf", "owner_telegram_id"):
        assert private not in serialized
    assert public["store"]["support_contact"] == "test-support@example.invalid"
    assert public["store"]["refund_policy"] == "Test policy only."
    assert public["store"]["terms_policy"] == "Test terms only."
    assert await db.get_store_by_slug("not-a-store") is None


@pytest.mark.asyncio
async def test_sales_blocked_until_support_and_policy_configured(tmp_path):
    db = TenantDatabase(str(tmp_path / "shop.db"))
    await db.initialize()
    tenant = await db.get_or_create_tenant(6190)
    account = await db.get_or_create_account(tenant["id"], 6190, "Creator", "business")
    store = await db.save_creator_store(tenant["id"], account["id"], "incomplete-store", "Creator Shop", "", True)
    product_id = await make_product(db, tenant, account, store)
    service = CreatorStoreService(db)
    with pytest.raises(ValueError, match="destek iletişimi"):
        await service.create_invoice(store["slug"], product_id, 777)
    assert await db.get_shop_order("missing") is None


@pytest.mark.asyncio
async def test_invoice_persisted_before_seller_bot_call_and_one_time_stars(tmp_path):
    db = TenantDatabase(str(tmp_path / "shop.db"))
    await db.initialize()
    tenant, account, store = await make_seller(db)
    product_id = await make_product(db, tenant, account, store)
    service = CreatorStoreService(db)
    mock_identity(service, account["id"])
    calls = []

    async def api(token, method, *, data=None, files=None):
        calls.append((method, dict(data or {})))
        order_id = (data or {}).get("payload", "").removeprefix("shop:")
        order = await db.get_shop_order(order_id)
        assert order and order["status"] == "pending"
        assert token == "seller-token"
        return "https://t.me/$invoice"

    service.secretary._api = api
    result = await service.create_invoice(store["slug"], product_id, 777)
    method, data = calls[0]
    assert method == "createInvoiceLink"
    assert data["currency"] == "XTR" and data["provider_token"] == ""
    assert '"amount": 125' in data["prices"]
    assert "subscription_period" not in data
    assert set(result) == {"invoice_link", "order_id", "access_token"}
    order = await db.get_shop_order(result["order_id"])
    assert order["status"] == "pending" and order["buyer_telegram_id"] == 777


@pytest.mark.asyncio
async def test_invoice_failure_is_persisted_and_does_not_fake_payment(tmp_path):
    db = TenantDatabase(str(tmp_path / "shop.db"))
    await db.initialize()
    tenant, account, store = await make_seller(db)
    product_id = await make_product(db, tenant, account, store)
    service = CreatorStoreService(db)
    mock_identity(service, account["id"])

    async def api(*args, **kwargs):
        raise RuntimeError("network unavailable")
    service.secretary._api = api
    with pytest.raises(RuntimeError, match="network unavailable"):
        await service.create_invoice(store["slug"], product_id, 777)
    async with aiosqlite.connect(db.db_path) as connection:
        row = await (await connection.execute(
            "SELECT status,invoice_failed_at,paid_at FROM creator_shop_orders"
        )).fetchone()
    assert row[0] == "expired" and row[1] and row[2] is None


@pytest.mark.asyncio
async def test_precheckout_validates_payer_currency_and_exact_stars_then_delivery_is_idempotent(tmp_path, monkeypatch):
    db = TenantDatabase(str(tmp_path / "shop.db"))
    await db.initialize()
    tenant, account, store = await make_seller(db)
    product_id = await make_product(db, tenant, account, store)
    service = CreatorStoreService(db)
    mock_identity(service, account["id"])
    monkeypatch.setattr(service.secretary, "_api", lambda *a, **k: None)
    async def api(token, method, *, data=None, files=None):
        if method == "createInvoiceLink":
            return "https://t.me/$invoice"
        return {"message_id": 99}
    monkeypatch.setattr(service.secretary, "_api", api)
    invoice = await service.create_invoice(store["slug"], product_id, 777)
    order = await db.get_shop_order(invoice["order_id"])
    query = {"id": "pc-1", "from": {"id": 777}, "invoice_payload": order["invoice_payload"],
             "currency": "XTR", "total_amount": 124}
    assert not await service.handle_pre_checkout(query, account["id"])
    unbound = await db.get_shop_order(invoice["order_id"])
    assert unbound["buyer_telegram_id"] == 777
    assert not await db.validate_shop_pre_checkout(invoice_payload=order["invoice_payload"], payer_id=777,
                                                    currency="USD", amount=125)
    query["total_amount"] = 125
    assert await service.handle_pre_checkout(query, account["id"])
    assert not await db.validate_shop_pre_checkout(invoice_payload=order["invoice_payload"], payer_id=778,
                                                    currency="XTR", amount=125)
    payment = {"message_id": 33, "from": {"id": 777}, "successful_payment": {
        "invoice_payload": order["invoice_payload"], "currency": "XTR", "total_amount": 125,
        "telegram_payment_charge_id": "charge-unique-1", "provider_payment_charge_id": "",
    }}
    first = await service.handle_successful_payment(payment)
    second = await service.handle_successful_payment(payment)
    assert first["status"] == second["status"] == "delivered"
    assert first["duplicate"] is False and second["duplicate"] is True
    current = await db.get_shop_order(invoice["order_id"])
    assert current["delivery_status"] == "delivered"
    assert await service.buyer_order(invoice["order_id"], invoice["access_token"])
    with pytest.raises(ValueError):
        await service.buyer_order(invoice["order_id"], "wrong-public-token-value")
    with pytest.raises(ValueError):
        await db.apply_shop_successful_payment(
            order_id=invoice["order_id"], invoice_payload=order["invoice_payload"], payer_id=999,
            currency="XTR", amount=125, telegram_charge_id="charge-other",
        )


@pytest.mark.asyncio
async def test_verified_payment_settles_if_order_expires_before_update_processing(tmp_path):
    db = TenantDatabase(str(tmp_path / "shop.db"))
    await db.initialize()
    tenant, account, store = await make_seller(db)
    product_id = await make_product(db, tenant, account, store)
    order_id = "late-payment-order"
    await db.create_shop_order(order_id=order_id, slug=store["slug"], product_id=product_id,
                               access_token_hash="access-token-hash", invoice_payload=f"shop:{order_id}")
    async with aiosqlite.connect(db.db_path) as connection:
        await connection.execute(
            "UPDATE creator_shop_orders SET created_at=datetime('now', '-31 minutes') WHERE id=?",
            (order_id,),
        )
        await connection.commit()
    assert await db.expire_stale_shop_orders() == 1

    payment = await db.apply_shop_successful_payment(
        order_id=order_id, invoice_payload=f"shop:{order_id}", payer_id=777, currency="XTR",
        amount=125, telegram_charge_id="late-telegram-charge",
    )

    assert payment["status"] == "paid"
    order = await db.get_shop_order(order_id)
    assert order["status"] == "paid"


@pytest.mark.asyncio
async def test_buyer_order_history_is_scoped_and_includes_vip_access(tmp_path):
    db = TenantDatabase(str(tmp_path / "shop.db"))
    await db.initialize()
    tenant, account, store = await make_seller(db)
    product_id = await make_product(db, tenant, account, store, product_type="vip")
    for order_id, buyer_id in (("history-owner", 777), ("history-other", 778)):
        await db.create_shop_order(order_id=order_id, slug=store["slug"], product_id=product_id,
                                   access_token_hash="x", invoice_payload=f"shop:{order_id}",
                                   buyer_telegram_id=buyer_id)
    await db.apply_shop_successful_payment(
        order_id="history-owner", invoice_payload="shop:history-owner", payer_id=777, currency="XTR",
        amount=125, telegram_charge_id="history-charge",
    )
    async with aiosqlite.connect(db.db_path) as connection:
        await connection.execute(
            "UPDATE creator_shop_entitlements SET invite_link='https://t.me/+history' WHERE order_id='history-owner'"
        )
        await connection.execute(
            "UPDATE creator_shop_orders SET status='delivered',delivery_status='delivered' WHERE id='history-owner'"
        )
        await connection.commit()

    orders = await db.list_buyer_shop_orders(777)
    assert len(orders) == 1
    assert orders[0]["order_id"] == "history-owner"
    assert orders[0]["status"] == "delivered"
    assert orders[0]["invite_link"] == "https://t.me/+history"
    other_orders = await db.list_buyer_shop_orders(778)
    assert [order["order_id"] for order in other_orders] == ["history-other"]


@pytest.mark.asyncio
async def test_finite_product_stock_is_reserved_and_released_for_expired_invoice(tmp_path):
    db = TenantDatabase(str(tmp_path / "shop.db"))
    await db.initialize()
    tenant, account, store = await make_seller(db)
    product_id = await make_product(db, tenant, account, store, stock=1)
    await db.create_shop_order(order_id="stock-reserved", slug=store["slug"], product_id=product_id,
                               access_token_hash="x", invoice_payload="shop:stock-reserved")
    product = await db.get_shop_product(store["slug"], product_id, active_only=False)
    assert product["stock_quantity"] == 0
    with pytest.raises(ValueError, match="tükendi"):
        await db.create_shop_order(order_id="stock-empty", slug=store["slug"], product_id=product_id,
                                   access_token_hash="x", invoice_payload="shop:stock-empty")

    async with aiosqlite.connect(db.db_path) as connection:
        await connection.execute(
            "UPDATE creator_shop_orders SET created_at=datetime('now','-31 minutes') WHERE id='stock-reserved'"
        )
        await connection.commit()
    assert await db.expire_stale_shop_orders(account_id=account["id"]) == 1
    product = await db.get_shop_product(store["slug"], product_id, active_only=False)
    assert product["stock_quantity"] == 1
    assert (await db.get_shop_order("stock-reserved"))["stock_reserved"] == 0

    await db.create_shop_order(order_id="stock-sold", slug=store["slug"], product_id=product_id,
                               access_token_hash="x", invoice_payload="shop:stock-sold")
    await db.apply_shop_successful_payment(
        order_id="stock-sold", invoice_payload="shop:stock-sold", payer_id=777, currency="XTR",
        amount=125, telegram_charge_id="stock-refund-charge",
    )
    service = CreatorStoreService(db)
    mock_identity(service, account["id"])

    async def api(token, method, *, data=None, files=None):
        return True if method == "refundStarPayment" else {"message_id": 1}

    service.secretary._api = api
    await service.refund_order(tenant["id"], account["id"], "stock-sold", "refund")
    product = await db.get_shop_product(store["slug"], product_id, active_only=False)
    assert product["stock_quantity"] == 1


@pytest.mark.asyncio
async def test_digital_delivery_sends_text_and_only_account_upload_files(tmp_path, monkeypatch):
    db = TenantDatabase(str(tmp_path / "shop.db"))
    await db.initialize()
    tenant, account, store = await make_seller(db)
    uploads = tmp_path / "data" / "creator_uploads" / str(tenant["id"]) / str(account["id"])
    uploads.mkdir(parents=True)
    (uploads / "gift.pdf").write_bytes(b"gift")
    relative = f"data/creator_uploads/{tenant['id']}/{account['id']}/gift.pdf"
    product_id = await make_product(db, tenant, account, store, files=[relative])
    product = await db.get_shop_product(store["slug"], product_id)
    invoice_order = await db.create_shop_order(order_id="digital-order", slug=store["slug"], product_id=product_id,
        access_token_hash="x", invoice_payload="shop:digital-order")
    await db.apply_shop_successful_payment(order_id="digital-order", invoice_payload="shop:digital-order",
        payer_id=777, currency="XTR", amount=125, telegram_charge_id="digital-charge")
    import services.telegram.creator_store as module
    monkeypatch.setattr(module, "__file__", str(tmp_path / "services" / "telegram" / "creator_store.py"))
    service = CreatorStoreService(db)
    mock_identity(service, account["id"])
    calls = []
    async def api(token, method, *, data=None, files=None):
        calls.append((method, dict(data or {}), files))
        return {"message_id": 5}
    service.secretary._api = api
    assert await service.deliver_paid_order("digital-order")
    assert [call[0] for call in calls] == ["sendMessage", "sendDocument"]
    assert calls[0][1]["text"] == "digital payload"
    assert calls[1][2]["document"][0] == "gift.pdf"
    assert (await db.get_shop_order("digital-order"))["status"] == "delivered"


@pytest.mark.asyncio
async def test_vip_grant_manual_renewal_expiry_and_refund_revoke(tmp_path):
    db = TenantDatabase(str(tmp_path / "shop.db"))
    await db.initialize()
    tenant, account, store = await make_seller(db)
    product_id = await make_product(db, tenant, account, store, product_type="vip", price=350)
    service = CreatorStoreService(db)
    mock_identity(service, account["id"])
    calls = []
    async def api(token, method, *, data=None, files=None):
        calls.append((method, dict(data or {})))
        if method == "createInvoiceLink": return "https://t.me/$invoice"
        if method == "getMe": return {"id": 801}
        if method == "getChatMember": return {"status": "administrator", "can_invite_users": True}
        if method == "createChatInviteLink": return {"invite_link": "https://t.me/+vip-invite"}
        if method == "refundStarPayment": return True
        return {"ok": True}
    service.secretary._api = api

    async def buy(order_suffix, payer):
        order_id = f"vip-{order_suffix}"
        payload = f"shop:{order_id}"
        await db.create_shop_order(order_id=order_id, slug=store["slug"], product_id=product_id,
                                   access_token_hash="x", invoice_payload=payload)
        return await db.apply_shop_successful_payment(order_id=order_id, invoice_payload=payload,
            payer_id=payer, currency="XTR", amount=350, telegram_charge_id=f"charge-{order_suffix}")

    first = await buy("1", 777)
    assert first["membership_expires_at"]
    assert await service.deliver_paid_order("vip-1")
    entitlement = await db.get_shop_entitlement("vip-1")
    assert entitlement["invite_link"] == "https://t.me/+vip-invite"
    assert (await db.get_shop_order("vip-1"))["status"] == "delivered"
    second = await buy("2", 777)
    assert second["membership_expires_at"] > first["membership_expires_at"]

    async with aiosqlite.connect(db.db_path) as connection:
        await connection.execute("UPDATE creator_shop_entitlements SET membership_expires_at='2000-01-01T00:00:00' WHERE order_id='vip-1'")
        await connection.commit()
    counts = await service.run_maintenance_once()
    assert counts["revoked"] >= 1
    assert (await db.get_shop_entitlement("vip-1"))["revoke_status"] == "revoked"

    refund = await service.refund_order(tenant["id"], account["id"], "vip-2", "Buyer request")
    assert refund == {"order_id": "vip-2", "status": "refunded", "access_revocation": "complete"}
    assert (await db.get_shop_entitlement("vip-2"))["revoke_status"] == "revoked"
    assert any(method == "refundStarPayment" and data["telegram_payment_charge_id"] == "charge-2"
               and data["user_id"] == 777 for method, data in calls)
    assert any(method == "banChatMember" for method, _ in calls)
    assert any(method == "unbanChatMember" for method, _ in calls)
    before_duplicate = len([call for call in calls if call[0] == "refundStarPayment"])
    assert (await service.refund_order(tenant["id"], account["id"], "vip-2", "repeat"))["idempotent"]
    assert len([call for call in calls if call[0] == "refundStarPayment"]) == before_duplicate




@pytest.mark.asyncio
async def test_failed_delivery_is_explicit_and_retryable(tmp_path):
    db = TenantDatabase(str(tmp_path / "shop.db"))
    await db.initialize()
    tenant, account, store = await make_seller(db)
    product_id = await make_product(db, tenant, account, store)
    await db.create_shop_order(order_id="retry-order", slug=store["slug"], product_id=product_id,
                               access_token_hash="x", invoice_payload="shop:retry-order")
    await db.apply_shop_successful_payment(order_id="retry-order", invoice_payload="shop:retry-order",
        payer_id=777, currency="XTR", amount=125, telegram_charge_id="retry-charge")
    service = CreatorStoreService(db)
    mock_identity(service, account["id"])
    calls = 0
    async def api(token, method, *, data=None, files=None):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("delivery temporarily unavailable")
        return {"message_id": 9}
    service.secretary._api = api
    assert not await service.deliver_paid_order("retry-order")
    failed = await db.get_shop_order("retry-order")
    assert failed["status"] == "delivery_failed" and failed["delivery_error"]
    result = await service.run_maintenance_once()
    assert result["delivery_retries"] == 1
    assert (await db.get_shop_order("retry-order"))["status"] == "delivered"


@pytest.mark.asyncio
async def test_vip_checkout_serializes_same_buyer_but_not_other_buyers(tmp_path):
    db = TenantDatabase(str(tmp_path / "shop.db"))
    await db.initialize()
    tenant, account, store = await make_seller(db)
    product_id = await make_product(db, tenant, account, store, product_type="vip")
    for order_id in ("vip-first", "vip-second", "vip-other-buyer"):
        await db.create_shop_order(order_id=order_id, slug=store["slug"], product_id=product_id,
                                   access_token_hash="hash", invoice_payload=f"shop:{order_id}")
    assert await db.validate_shop_pre_checkout(invoice_payload="shop:vip-first", payer_id=777,
                                               currency="XTR", amount=125)
    assert not await db.validate_shop_pre_checkout(invoice_payload="shop:vip-second", payer_id=777,
                                                   currency="XTR", amount=125)
    assert await db.validate_shop_pre_checkout(invoice_payload="shop:vip-other-buyer", payer_id=778,
                                               currency="XTR", amount=125)


@pytest.mark.asyncio
async def test_vip_renewal_reminder_sends_one_stars_invoice(tmp_path):
    db = TenantDatabase(str(tmp_path / "shop.db"))
    await db.initialize()
    tenant, account, store = await make_seller(db)
    product_id = await make_product(db, tenant, account, store, product_type="vip", price=350)
    order_id = "vip-reminder-source"
    await db.create_shop_order(order_id=order_id, slug=store["slug"], product_id=product_id,
                               access_token_hash="x", invoice_payload=f"shop:{order_id}")
    await db.apply_shop_successful_payment(
        order_id=order_id, invoice_payload=f"shop:{order_id}", payer_id=777, currency="XTR",
        amount=350, telegram_charge_id="vip-reminder-charge",
    )
    async with aiosqlite.connect(db.db_path) as connection:
        await connection.execute(
            "UPDATE creator_shop_entitlements SET membership_expires_at=datetime('now','+2 days') WHERE order_id=?",
            (order_id,),
        )
        await connection.commit()
    other_tenant, other_account, other_store = await make_seller(db, telegram_id=6002)
    other_product_id = await make_product(db, other_tenant, other_account, other_store, product_type="vip", price=350)
    other_order_id = "other-seller-reminder"
    await db.create_shop_order(order_id=other_order_id, slug=other_store["slug"], product_id=other_product_id,
                               access_token_hash="x", invoice_payload=f"shop:{other_order_id}")
    await db.apply_shop_successful_payment(
        order_id=other_order_id, invoice_payload=f"shop:{other_order_id}", payer_id=888, currency="XTR",
        amount=350, telegram_charge_id="other-seller-reminder-charge",
    )
    async with aiosqlite.connect(db.db_path) as connection:
        await connection.execute(
            "UPDATE creator_shop_entitlements SET membership_expires_at=datetime('now','+2 days') WHERE order_id=?",
            (other_order_id,),
        )
        await connection.commit()

    service = CreatorStoreService(db)
    mock_identity(service, account["id"])
    calls = []

    async def api(token, method, *, data=None, files=None):
        calls.append((method, dict(data or {})))
        if method == "createInvoiceLink":
            return "https://t.me/$renewal"
        return {"message_id": 900}

    service.secretary._api = api
    result = await service.run_maintenance_once(account_id=account["id"])
    assert result["renewal_reminders"] == 1
    reminder = await db.get_shop_entitlement(order_id)
    assert reminder["renewal_reminder_status"] == "sent"
    assert reminder["renewal_invoice_link"] == "https://t.me/$renewal"
    other_reminder = await db.get_shop_entitlement(other_order_id)
    assert other_reminder["renewal_reminder_status"] == "pending"
    assert reminder["renewal_reminder_order_id"]
    renewal_order = await db.get_shop_order(reminder["renewal_reminder_order_id"])
    assert renewal_order["buyer_telegram_id"] == 777
    assert renewal_order["status"] == "pending"
    message = next(data for method, data in calls if method == "sendMessage")
    assert "30 gün yenileyebilirsiniz" in message["text"]
    assert "otomatik tahsilat yapılmaz" in message["text"].casefold()
    assert "https://t.me/$renewal" in message["reply_markup"]

    again = await service.run_maintenance_once(account_id=account["id"])
    assert again["renewal_reminders"] == 0
    assert len([method for method, _ in calls if method == "createInvoiceLink"]) == 1


@pytest.mark.asyncio
async def test_refund_only_commits_after_telegram_success_and_rejects_foreign_order(tmp_path):
    db = TenantDatabase(str(tmp_path / "shop.db"))
    await db.initialize()
    tenant, account, store = await make_seller(db)
    product_id = await make_product(db, tenant, account, store)
    await db.create_shop_order(order_id="refund-order", slug=store["slug"], product_id=product_id,
                               access_token_hash="x", invoice_payload="shop:refund-order")
    await db.apply_shop_successful_payment(order_id="refund-order", invoice_payload="shop:refund-order",
        payer_id=777, currency="XTR", amount=125, telegram_charge_id="refund-charge")
    service = CreatorStoreService(db)
    mock_identity(service, account["id"])
    async def fail(*args, **kwargs): raise RuntimeError("telegram outage")
    service.secretary._api = fail
    with pytest.raises(RuntimeError):
        await service.refund_order(tenant["id"], account["id"], "refund-order", "return")
    order = await db.get_shop_order("refund-order")
    assert order["status"] == "refund_failed" and order["refunded_at"] is None
    with pytest.raises(ValueError, match="bulunamadı"):
        await db.claim_shop_refund("refund-order", tenant["id"] + 100, account["id"], "foreign")




@pytest.mark.asyncio
async def test_rest_contract_public_purchase_status_and_seller_tenant_checks(tmp_path, monkeypatch):
    import apis.miniapp_api as api_module
    from httpx import ASGITransport, AsyncClient
    from services.telegram.seller_secretary import SellerSecretaryService

    db = TenantDatabase(str(tmp_path / "shop.db"))
    await db.initialize()
    tenant, account, store = await make_seller(db, 6311)
    other_tenant, other_account, _ = await make_seller(db, 6312)
    product_id = await make_product(db, tenant, account, store)
    monkeypatch.setattr(api_module, "db", db)
    monkeypatch.setattr(SellerSecretaryService, "identity", lambda self, account_id: _fake_identity(account_id, account["id"]))

    async def api(self, token, method, *, data=None, files=None):
        if method == "createInvoiceLink":
            return "https://t.me/$public-invoice"
        return {"message_id": 1}
    monkeypatch.setattr(SellerSecretaryService, "_api", api)
    async def admin():
        return {"tenant_id": tenant["id"], "telegram_id": tenant["telegram_id"], "role": "admin"}
    api_module.app.dependency_overrides[api_module.get_current_tenant] = admin
    try:
        async with AsyncClient(transport=ASGITransport(app=api_module.app), base_url="http://test") as client:
            storefront = await client.get(f"/api/shop/{store['slug']}")
            assert storefront.status_code == 200
            body = storefront.json()
            assert body["products"][0]["product_id"] == product_id
            assert "delivery_text" not in str(body) and "account_id" not in str(body)
            monkeypatch.setattr(api_module, "BOT_TOKEN", "test-webapp-bot-token")
            signed_init_data = _signed_init_data(api_module.BOT_TOKEN, 777)
            invoice = await client.post(
                f"/api/shop/{store['slug']}/products/{product_id}/invoice",
                json={"init_data": signed_init_data, "telegram_id": 999},
            )
            assert invoice.status_code == 200
            bound_order = await db.get_shop_order(invoice.json()["order_id"])
            assert bound_order["buyer_telegram_id"] == 777
            assert bound_order["buyer_telegram_id"] != 999
            async with aiosqlite.connect(db.db_path) as connection:
                before_rejections = (await (await connection.execute(
                    "SELECT COUNT(*) FROM creator_shop_orders"
                )).fetchone())[0]
            monkeypatch.setattr(api_module, "BOT_TOKEN", "")
            unavailable = await client.post(
                f"/api/shop/{store['slug']}/products/{product_id}/invoice",
                json={"init_data": signed_init_data, "telegram_id": 999},
            )
            assert unavailable.status_code == 503
            monkeypatch.setattr(api_module, "BOT_TOKEN", "test-webapp-bot-token")
            invalid = await client.post(
                f"/api/shop/{store['slug']}/products/{product_id}/invoice",
                json={"init_data": signed_init_data + "x", "telegram_id": 999},
            )
            assert invalid.status_code == 401
            async with aiosqlite.connect(db.db_path) as connection:
                after_rejections = (await (await connection.execute(
                    "SELECT COUNT(*) FROM creator_shop_orders"
                )).fetchone())[0]
            assert after_rejections == before_rejections
            purchase = invoice.json()
            status_url = f"/api/shop/orders/{purchase['order_id']}"
            query_only = await client.get(status_url, params={"access_token": purchase["access_token"]})
            assert query_only.status_code == 422
            status_response = await client.get(
                status_url, headers={"X-Order-Access-Token": purchase["access_token"]},
            )
            assert status_response.status_code == 200 and status_response.json()["status"] == "pending"
            history = await client.post(
                "/api/shop/orders/history", json={"init_data": signed_init_data},
            )
            assert history.status_code == 200
            assert history.headers["cache-control"] == "no-store"
            assert [item["order_id"] for item in history.json()["orders"]] == [purchase["order_id"]]
            other_buyer_history = await client.post(
                "/api/shop/orders/history", json={"init_data": _signed_init_data(api_module.BOT_TOKEN, 999)},
            )
            assert other_buyer_history.status_code == 200 and other_buyer_history.json()["orders"] == []
            wrong_header = await client.get(
                status_url, headers={"X-Order-Access-Token": "wrong-public-token-value"},
            )
            assert wrong_header.status_code == 404
            seller = await client.get("/api/creators/store", params={"account_id": account["id"]})
            assert seller.status_code == 200 and seller.json()["store"]["slug"] == store["slug"]
            assert seller.json()["store"]["support_contact"] == "test-support@example.invalid"
            update_store = await client.post("/api/creators/store", json={
                "account_id": account["id"], "display_name": "Updated Shop", "description": "About",
                "support_contact": "https://support.example.invalid/help",
                "refund_policy": "Seller-authored refund terms.",
                "terms_policy": "Seller-authored terms.", "is_active": True,
            })
            assert update_store.status_code == 200
            assert update_store.json()["store"]["slug"] == store["slug"]
            public_after = await client.get(f"/api/shop/{store['slug']}")
            assert public_after.json()["store"]["support_contact"] == "https://support.example.invalid/help"
            assert public_after.json()["store"]["refund_policy"] == "Seller-authored refund terms."
            assert public_after.json()["store"]["terms_policy"] == "Seller-authored terms."
            incomplete = await client.post("/api/creators/store", json={
                "account_id": account["id"], "display_name": "Updated Shop",
                "support_contact": "", "refund_policy": "", "terms_policy": "", "is_active": True,
            })
            assert incomplete.status_code == 200
            before_incomplete_checkout = await db.list_shop_orders(tenant["id"], account["id"])
            blocked_checkout = await client.post(
                f"/api/shop/{store['slug']}/products/{product_id}/invoice",
                json={"init_data": signed_init_data},
            )
            assert blocked_checkout.status_code == 409
            assert len(await db.list_shop_orders(tenant["id"], account["id"])) == len(before_incomplete_checkout)
            unsafe_contact = await client.post("/api/creators/store", json={
                "account_id": account["id"], "display_name": "Updated Shop",
                "support_contact": "http://unsafe.example.invalid", "refund_policy": "Policy",
                "terms_policy": "Terms",
            })
            assert unsafe_contact.status_code == 400
            too_long_policy = await client.post("/api/creators/store", json={
                "account_id": account["id"], "display_name": "Updated Shop",
                "support_contact": "test-support@example.invalid", "refund_policy": "x" * 4001,
                "terms_policy": "Terms",
            })
            assert too_long_policy.status_code == 422
            foreign = await client.get("/api/creators/store", params={"account_id": other_account["id"]})
            assert foreign.status_code == 404
    finally:
        api_module.app.dependency_overrides.pop(api_module.get_current_tenant, None)


def _signed_init_data(bot_token, telegram_id):
    import hashlib
    import hmac
    import json
    import time
    from urllib.parse import urlencode

    values = {"auth_date": str(int(time.time())), "query_id": "AAE-test-query",
              "user": json.dumps({"id": telegram_id, "first_name": "Buyer"}, separators=(",", ":"))}
    check = "\n".join(f"{key}={value}" for key, value in sorted(values.items()))
    secret = hmac.new(b"WebAppData", bot_token.encode(), hashlib.sha256).digest()
    values["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
    return urlencode(values)


async def _fake_identity(account_id, expected_account_id):
    assert int(account_id) == int(expected_account_id)
    return {"token": "seller-token", "bot_id": 801, "account": {"id": account_id}}




@pytest.mark.asyncio
async def test_creator_upload_accepts_pdf_zip_up_to_ten_and_delivery_paths_stay_account_scoped(tmp_path, monkeypatch):
    import apis.miniapp_api as api_module
    import services.telegram.creator_store as creator_store_module
    from httpx import ASGITransport, AsyncClient
    from pathlib import Path
    from services.telegram.seller_secretary import SellerSecretaryError

    db = TenantDatabase(str(tmp_path / "shop.db"))
    await db.initialize()
    tenant, account, _ = await make_seller(db, 6401)
    _, other_account, _ = await make_seller(db, 6402)
    upload_root = tmp_path / "data" / "creator_uploads"
    monkeypatch.setattr(api_module, "db", db)
    monkeypatch.setattr(api_module, "CREATOR_UPLOAD_DIR", str(upload_root))
    monkeypatch.setattr(api_module, "__file__", str(tmp_path / "apis" / "miniapp_api.py"))
    monkeypatch.setattr(creator_store_module, "__file__", str(tmp_path / "services" / "telegram" / "creator_store.py"))

    async def editor():
        return {"tenant_id": tenant["id"], "telegram_id": tenant["telegram_id"], "role": "editor"}
    api_module.app.dependency_overrides[api_module.get_current_tenant] = editor
    try:
        async with AsyncClient(transport=ASGITransport(app=api_module.app), base_url="http://test") as client:
            file_specs = [
                ("guide.pdf", b"pdf", "application/pdf"),
                ("archive.zip", b"zip", "application/zip"),
                ("photo.jpg", b"jpg", "image/jpeg"),
                ("clip.mp4", b"mp4", "video/mp4"),
            ] + [(f"asset-{index}.pdf", b"file", "application/pdf") for index in range(6)]
            response = await client.post(
                "/api/creators/upload",
                data={"account_id": str(account["id"]), "creator": "general"},
                files=[("files", spec) for spec in file_specs],
            )
            assert response.status_code == 200
            body = response.json()
            assert body["total_files"] == 10
            assert {item["media_type"] for item in body["files"]} == {"document", "photo", "video"}
            assert all((tmp_path / path).resolve().is_file() for path in body["storage_paths"])
            account_root = (upload_root / str(tenant["id"]) / str(account["id"])).resolve()
            resolved = CreatorStoreService._validated_paths({
                "tenant_id": tenant["id"], "account_id": account["id"],
                "delivery_file_paths": body["storage_paths"],
            })
            assert len(resolved) == 10 and all(path.is_relative_to(account_root) for path in resolved)

            too_many = await client.post(
                "/api/creators/upload",
                data={"account_id": str(account["id"])},
                files=[("files", (f"{index}.pdf", b"x", "application/pdf")) for index in range(11)],
            )
            assert too_many.status_code == 400
            unsupported = await client.post(
                "/api/creators/upload",
                data={"account_id": str(account["id"])},
                files=[("files", ("payload.exe", b"x", "application/octet-stream"))],
            )
            assert unsupported.status_code == 400

            foreign_root = upload_root / str(tenant["id"]) / str(other_account["id"])
            foreign_root.mkdir(parents=True, exist_ok=True)
            foreign_file = foreign_root / "foreign.pdf"
            foreign_file.write_bytes(b"not this account")
            with pytest.raises(SellerSecretaryError, match="yükleme alanında bulunamadı"):
                CreatorStoreService._validated_paths({
                    "tenant_id": tenant["id"], "account_id": account["id"],
                    "delivery_file_paths": [str(foreign_file)],
                })
            escape = account_root / "escape.pdf"
            escape.symlink_to(foreign_file)
            with pytest.raises(SellerSecretaryError, match="yükleme alanında bulunamadı"):
                CreatorStoreService._validated_paths({
                    "tenant_id": tenant["id"], "account_id": account["id"],
                    "delivery_file_paths": [str(escape)],
                })
    finally:
        api_module.app.dependency_overrides.pop(api_module.get_current_tenant, None)


@pytest.mark.asyncio
async def test_refund_endpoint_requires_admin_role(monkeypatch):
    import apis.miniapp_api as api_module
    from httpx import ASGITransport, AsyncClient

    async def viewer():
        return {"tenant_id": 9999, "telegram_id": 41, "role": "viewer"}
    api_module.app.dependency_overrides[api_module.get_current_tenant] = viewer
    try:
        async with AsyncClient(transport=ASGITransport(app=api_module.app), base_url="http://test") as client:
            response = await client.post("/api/creators/store/orders/abc/refund", json={
                "account_id": 123, "reason": "buyer request",
            })
        assert response.status_code == 403
    finally:
        api_module.app.dependency_overrides.pop(api_module.get_current_tenant, None)
