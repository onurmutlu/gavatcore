from datetime import datetime, timedelta, timezone

import aiosqlite
import httpx
import pytest

from apis import miniapp_api as api
from core.tenant_models import TenantDatabase


@pytest.mark.asyncio
async def test_account_dm_settings_api_is_tenant_scoped_and_adult_gate(tmp_path, monkeypatch):
    db = TenantDatabase(str(tmp_path / "account-dm.sqlite"))
    await db.initialize()
    tenant = await db.get_or_create_tenant(7101)
    other = await db.get_or_create_tenant(7102)
    account = await db.get_or_create_account(tenant["id"], 7101, "Lara", "business")
    outsider = await db.get_or_create_account(other["id"], 7102, "Geisha", "business")
    await db.upsert_business_connection(account["id"], 905, "lara-api-conn", 7101, 2, True, True)
    await db.get_or_create_dm_thread(tenant["id"], account["id"], "lara-api-conn", 888)
    future = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
    async with aiosqlite.connect(db.db_path) as sql:
        await sql.execute("UPDATE account_licenses SET gpt_addon_expires_at = ? WHERE account_id = ?", (future, account["id"]))
        await sql.commit()

    monkeypatch.setattr(api, "db", db)
    api.app.dependency_overrides[api.get_current_tenant] = lambda: {
        "tenant_id": tenant["id"], "telegram_id": 7101, "role": "owner"
    }
    payload = {
        "is_enabled": True, "gpt_enabled": True, "first_reply_enabled": True,
        "first_reply_text": "Merhaba", "welcome_message": "Merhaba", "services": [],
        "invite_text": "", "invite_url": "", "persona_prompt": "Lara olarak konuş",
        "tone": "flirty", "adult_mode_enabled": True,
    }
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=api.app), base_url="http://test") as client:
            saved = await client.post(f"/api/accounts/{account['id']}/dm-settings", json=payload)
            assert saved.status_code == 200, saved.text
            assert saved.json()["settings"]["persona_prompt"] == "Lara olarak konuş"
            blocked = await client.get(f"/api/accounts/{outsider['id']}/dm-settings")
            assert blocked.status_code == 404
            marked = await client.post(f"/api/accounts/{account['id']}/adult-verification", json={
                "connection_id": "lara-api-conn", "chat_id": 888, "verified": True,
                "verification_note": "Harici 18+ doğrulama tamamlandı",
            })
            assert marked.status_code == 200, marked.text
            thread = await db.get_secretary_dm_thread(account["id"], "lara-api-conn", 888)
            assert thread["adult_verified"] == 1 and thread["adult_opt_in"] == 0
    finally:
        api.app.dependency_overrides.clear()
