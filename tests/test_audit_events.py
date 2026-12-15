"""Tenant audit events are scoped, append-only, filterable, and role protected."""

import aiosqlite
import pytest
from fastapi import HTTPException

from apis import miniapp_api
from core.tenant_models import TenantDatabase


@pytest.mark.asyncio
async def test_audit_events_are_tenant_scoped_filterable_and_append_only(tmp_path):
    database = TenantDatabase(str(tmp_path / "audit.sqlite"))
    await database.initialize()
    first = await database.get_or_create_tenant(101, first_name="First")
    second = await database.get_or_create_tenant(202, first_name="Second")

    await database.record_audit_event(
        first["id"], "dm", "dm.updated", "DM ayarları güncellendi",
        actor_telegram_id=101, actor_role="owner", target_type="bot", target_id=7,
        metadata={"enabled": True},
    )
    await database.record_audit_event(
        first["id"], "billing", "credit.granted", "250 kredi eklendi",
        actor_telegram_id=999, actor_role="super_admin", outcome="success",
        metadata={"amount": 250}, request_id="audit-credit-one",
    )
    await database.record_audit_event(
        second["id"], "team", "team.changed", "Ekip değişti",
        actor_telegram_id=202, actor_role="owner",
    )

    result = await database.list_audit_events(first["id"])
    assert result["total"] == 2
    assert {event["category"] for event in result["events"]} == {"dm", "billing"}
    assert all(event["tenant_id"] == first["id"] for event in result["events"])
    assert result["events"][0]["metadata"] == {"amount": 250}

    filtered = await database.list_audit_events(
        first["id"], category="dm", actor_telegram_id=101, search="ayarları"
    )
    assert filtered["total"] == 1
    event_id = filtered["events"][0]["id"]

    async with aiosqlite.connect(database.db_path) as connection:
        with pytest.raises(aiosqlite.IntegrityError, match="append-only"):
            await connection.execute(
                "UPDATE tenant_audit_events SET summary='changed' WHERE id=?", (event_id,)
            )
        with pytest.raises(aiosqlite.IntegrityError, match="append-only"):
            await connection.execute("DELETE FROM tenant_audit_events WHERE id=?", (event_id,))


@pytest.mark.asyncio
async def test_audit_api_requires_admin_and_remains_tenant_scoped(tmp_path, monkeypatch):
    database = TenantDatabase(str(tmp_path / "audit-api.sqlite"))
    await database.initialize()
    tenant = await database.get_or_create_tenant(101)
    await database.record_audit_event(
        tenant["id"], "auth", "auth.login", "Giriş başarılı", actor_telegram_id=101
    )
    monkeypatch.setattr(miniapp_api, "db", database)

    with pytest.raises(HTTPException) as denied:
        await miniapp_api.list_audit_events(
            50, 0, None, None, None, None, None, None,
            {"tenant_id": tenant["id"], "telegram_id": 101, "role": "editor"},
        )
    assert denied.value.status_code == 403

    result = await miniapp_api.list_audit_events(
        50, 0, None, None, None, None, None, None,
        {"tenant_id": tenant["id"], "telegram_id": 101, "role": "admin"},
    )
    assert result["total"] == 1
    assert result["events"][0]["action"] == "auth.login"
