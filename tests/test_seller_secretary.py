import aiosqlite
import pytest

from core.tenant_models import TenantDatabase
from services.telegram.seller_secretary import SellerSecretaryError, SellerSecretaryService
import services.telegram.seller_secretary as seller_module


@pytest.mark.asyncio
async def test_seller_bot_balance_isolation_and_verified_reconciliation(tmp_path, monkeypatch):
    db = TenantDatabase(str(tmp_path / "seller.sqlite"))
    await db.initialize()
    tenant = await db.get_or_create_tenant(111)
    account = await db.get_or_create_account(tenant["id"], 111, "Lara", "business")
    await db.upsert_business_connection(account["id"], 901, "lara-conn", 111, 2, True, True)
    media_id = await db.create_creator_media(tenant["id"], account["id"], "Lara", "photo", "Set", "", "ignored.jpg")
    offer_id = await db.create_creator_offer(media_id, "Lara", 0, "", 250)
    publication_id = await db.record_paid_media_publication(offer_id, 777, 44, "request-123")

    monkeypatch.setenv(SellerSecretaryService.token_env_name(account["id"]), "lara-private-token")
    monkeypatch.setenv("BOT_TOKEN", "shared-token")
    service = SellerSecretaryService(db)
    transactions = [
        {"id": "sale-1", "amount": 250, "source": {"type": "user", "transaction_type": "paid_media_payment",
            "user": {"id": 777}, "paid_media_payload": f"offer:{offer_id}:request-123"}},
        {"id": "other-seller", "amount": 250, "source": {"type": "user", "transaction_type": "paid_media_payment",
            "user": {"id": 888}, "paid_media_payload": f"offer:{offer_id}:request-123"}},
        {"id": "sale-1", "amount": -250, "receiver": {"type": "user", "user": {"id": 777}}},
    ]

    async def fake_api(token, method, **kwargs):
        assert token == "lara-private-token"
        if method == "getMe":
            return {"id": 901, "username": "LaraSecretaryBot"}
        assert method == "getStarTransactions"
        return {"transactions": transactions}

    monkeypatch.setattr(service, "_api", fake_api)
    first = await service.sync_transactions(account["id"])
    assert first == {"added": 1, "refunded": 1, "unmatched": 1, "complete": True, "bot_id": 901}
    second = await service.sync_transactions(account["id"])
    assert second["added"] == second["refunded"] == 0
    summary = await db.get_creator_revenue_summary("Lara", tenant["id"], account["id"])
    assert summary["total_sales"] == 1
    assert summary["total_refunds"] == 1
    assert summary["total_stars"] == 0
    assert await db.get_seller_bot_sync(account["id"])
    with pytest.raises(aiosqlite.IntegrityError):
        await db.reserve_paid_media_publication(offer_id, 777, "request-123")

    other_tenant = await db.get_or_create_tenant(333)
    assert (await db.get_creator_revenue_summary("Lara", other_tenant["id"]))["total_sales"] == 0


@pytest.mark.asyncio
async def test_secretary_identity_rejects_shared_bot_and_unrelated_dm(tmp_path, monkeypatch):
    db = TenantDatabase(str(tmp_path / "seller.sqlite"))
    await db.initialize()
    tenant = await db.get_or_create_tenant(222)
    account = await db.get_or_create_account(tenant["id"], 222, "Geisha", "business")
    await db.upsert_business_connection(account["id"], 902, "geisha-conn", 222, 2, True, True)
    media_id = await db.create_creator_media(tenant["id"], account["id"], "Geisha", "video", "Clip", "", "ignored.mp4")
    offer_id = await db.create_creator_offer(media_id, "Geisha", 0, "", 150)
    offer = (await db.get_creator_offers(tenant["id"]))[0]
    service = SellerSecretaryService(db)
    monkeypatch.setenv("BOT_TOKEN", "shared-token")
    monkeypatch.setenv(service.token_env_name(account["id"]), "shared-token")
    with pytest.raises(SellerSecretaryError, match="Ortak GawatBaba"):
        await service.identity(account["id"])

    monkeypatch.setenv(service.token_env_name(account["id"]), "geisha-private-token")

    async def fake_api(token, method, **kwargs):
        return {"id": 902, "username": "GeishaSecretaryBot"}

    monkeypatch.setattr(service, "_api", fake_api)
    with pytest.raises(SellerSecretaryError, match="aktif, yanıtlanabilir"):
        await service.publish(offer, 999, "request-456")
    assert offer["id"] == offer_id


@pytest.mark.asyncio
async def test_paid_media_uses_own_bot_business_connection_and_reserves_key(tmp_path, monkeypatch):
    db = TenantDatabase(str(tmp_path / "publish.sqlite"))
    await db.initialize()
    tenant = await db.get_or_create_tenant(444)
    account = await db.get_or_create_account(tenant["id"], 444, "Lara", "business")
    await db.upsert_business_connection(account["id"], 904, "lara-business", 444, 2, True, True)
    await db.get_or_create_dm_thread(tenant["id"], account["id"], "lara-business", 777)
    async with aiosqlite.connect(db.db_path) as sql:
        await sql.execute("UPDATE account_dm_threads SET last_message_at = CURRENT_TIMESTAMP WHERE chat_id = 777")
        await sql.commit()
    upload = tmp_path / "data" / "creator_uploads" / str(tenant["id"]) / str(account["id"]) / "Lara"
    upload.mkdir(parents=True)
    (upload / "image.jpg").write_bytes(b"photo")
    relative = f"data/creator_uploads/{tenant['id']}/{account['id']}/Lara/image.jpg"
    media_id = await db.create_creator_media(tenant["id"], account["id"], "Lara", "photo", "Set", "", relative)
    offer_id = await db.create_creator_offer(media_id, "Lara", 0, "", 99)
    offer = (await db.get_creator_offers(tenant["id"]))[0]
    monkeypatch.setattr(seller_module, "__file__", str(tmp_path / "services" / "telegram" / "seller_secretary.py"))
    monkeypatch.setenv(SellerSecretaryService.token_env_name(account["id"]), "lara-own-token")
    service = SellerSecretaryService(db)
    calls = []

    async def fake_api(token, method, **kwargs):
        calls.append((token, method, kwargs))
        return {"id": 904, "username": "LaraSecretaryBot"} if method == "getMe" else {"message_id": 55}

    monkeypatch.setattr(service, "_api", fake_api)
    result = await service.publish(offer, 777, "request-unique-1")
    assert result["message_id"] == 55
    assert calls[-1][0:2] == ("lara-own-token", "sendPaidMedia")
    assert calls[-1][2]["data"]["business_connection_id"] == "lara-business"
    assert calls[-1][2]["data"]["chat_id"] == 777
    assert (await db.get_paid_media_publication("request-unique-1"))["status"] == "published"
    with pytest.raises(SellerSecretaryError, match="çift gönderim"):
        await service.publish(offer, 777, "request-unique-1")
    assert len([call for call in calls if call[1] == "sendPaidMedia"]) == 1
