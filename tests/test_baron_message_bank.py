import asyncio
import json
from pathlib import Path

import aiosqlite
import pytest
from fastapi import HTTPException

from apis import miniapp_api
from core.baron_message_bank import MessageBankConflict, read_message_bank, save_message_bank
from core.tenant_models import TenantDatabase


def test_message_bank_is_versioned_and_preserves_other_persona_fields(tmp_path: Path) -> None:
    path = tmp_path / "baron.json"
    original = {"name": "Baron", "nested": {"keep": True},
                "engaging_messages": ["İlk mesaj Bayanlar DM", "İkinci mesaj Bayanlar DM"]}
    path.write_text(json.dumps(original, ensure_ascii=False), encoding="utf-8")
    before = read_message_bank(path)
    updated = save_message_bank(
        path, ["İlk mesaj Bayanlar DM", "Yeni mesaj Bayanlar DM"], before["revision"]
    )
    assert updated["messages"][1] == "Yeni mesaj Bayanlar DM"
    assert json.loads(path.read_text(encoding="utf-8"))["nested"] == {"keep": True}
    with pytest.raises(MessageBankConflict):
        save_message_bank(path, ["Üçüncü mesaj Bayanlar DM"], before["revision"])
    assert read_message_bank(path) == updated


@pytest.mark.parametrize("messages", [
    [], ["Bitiş yanlış"], ["A Bayanlar DM", "A Bayanlar DM"], [" "],
])
def test_message_bank_rejects_invalid_or_duplicate_content(tmp_path: Path, messages: list[str]) -> None:
    path = tmp_path / "baron.json"
    path.write_text('{"engaging_messages":["Önceki Bayanlar DM"]}', encoding="utf-8")
    revision = read_message_bank(path)["revision"]
    with pytest.raises(ValueError):
        save_message_bank(path, messages, revision)
    assert read_message_bank(path)["messages"] == ["Önceki Bayanlar DM"]


def test_bot_templates_are_scoped_and_deletable(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def run() -> None:
        database = TenantDatabase(str(tmp_path / "tenants.sqlite"))
        await database.initialize()
        monkeypatch.setattr(miniapp_api, "db", database)
        first = await database.get_or_create_tenant(100)
        second = await database.get_or_create_tenant(200)
        bot_id = await database.save_or_update_bot(first["id"], "+10000000000", "One", "session", 101)
        template_id = await database.save_bot_template(
            bot_id, first["id"], 100, "Yöneticinin taslağı", 1440
        )
        teammate_id = await database.save_bot_template(
            bot_id, first["id"], 200, "Ekip üyesinin taslağı", 1440
        )
        owner_templates = await database.get_bot_templates(bot_id, first["id"], 100)
        member_templates = await database.get_bot_templates(bot_id, first["id"], 200)
        assert any(item["id"] == template_id for item in owner_templates)
        assert all(item["id"] != teammate_id for item in owner_templates)
        assert [item["id"] for item in member_templates] == [teammate_id]
        assert not await database.get_bot_templates(bot_id, second["id"], 200)
        with pytest.raises(ValueError):
            await database.save_bot_template(
                bot_id, first["id"], 200, "Başkasının taslağı", 1440, template_id
            )
        assert not await database.delete_bot_template(bot_id, first["id"], 200, template_id)
        with pytest.raises(HTTPException) as denied:
            await miniapp_api.delete_template(
                bot_id, template_id,
                current_tenant={"tenant_id": second["id"], "telegram_id": 200, "role": "owner"},
            )
        assert denied.value.status_code == 404
        assert await database.delete_bot_template(bot_id, first["id"], 100, template_id)
        assert not await database.delete_bot_template(bot_id, first["id"], 100, template_id)
        assert (await database.get_bot_templates(bot_id, first["id"], 200))[0]["id"] == teammate_id

    asyncio.run(run())


def test_legacy_templates_migrate_to_workspace_owner(tmp_path: Path) -> None:
    async def run() -> None:
        path = str(tmp_path / "legacy.sqlite")
        async with aiosqlite.connect(path) as connection:
            await connection.execute("CREATE TABLE tenants (id INTEGER PRIMARY KEY, telegram_id INTEGER UNIQUE, role TEXT)")
            await connection.execute("CREATE TABLE tenant_bots (id INTEGER PRIMARY KEY, tenant_id INTEGER, phone TEXT, bot_name TEXT)")
            await connection.execute("""CREATE TABLE tenant_bot_templates (
                id INTEGER PRIMARY KEY, bot_id INTEGER NOT NULL, template_text TEXT NOT NULL,
                interval_minutes INTEGER DEFAULT 30, is_active BOOLEAN DEFAULT 1,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)""")
            await connection.execute("INSERT INTO tenants VALUES (1, 100, 'user')")
            await connection.execute("INSERT INTO tenant_bots VALUES (10, 1, '+100', 'Legacy')")
            await connection.execute("INSERT INTO tenant_bot_templates (bot_id, template_text) VALUES (10, 'Eski taslak')")
            await connection.commit()
        database = TenantDatabase(path)
        await database.initialize()
        assert [item["template_text"] for item in await database.get_bot_templates(10, 1, 100)] == ["Eski taslak"]
        assert await database.get_bot_templates(10, 1, 200) == []
        await database.initialize()
        assert len(await database.get_bot_templates(10, 1, 100)) == 1

    asyncio.run(run())


@pytest.mark.asyncio
async def test_baron_bank_requires_super_admins_own_workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    database = TenantDatabase(str(tmp_path / "roles.sqlite"))
    await database.initialize()
    baron = await database.get_or_create_tenant(100)
    other = await database.get_or_create_tenant(200)
    monkeypatch.setattr(miniapp_api, "db", database)
    with pytest.raises(HTTPException) as denied:
        await miniapp_api.require_baron_message_admin(
            {"tenant_id": baron["id"], "telegram_id": 100, "role": "owner"}
        )
    assert denied.value.status_code == 403
    async with aiosqlite.connect(database.db_path) as connection:
        await connection.execute("UPDATE tenants SET role='super_admin' WHERE id=?", (baron["id"],))
        await connection.commit()
    assert await miniapp_api.require_baron_message_admin(
        {"tenant_id": baron["id"], "telegram_id": 100, "role": "owner"}
    )
    with pytest.raises(HTTPException):
        await miniapp_api.require_baron_message_admin(
            {"tenant_id": other["id"], "telegram_id": 100, "role": "admin"}
        )


@pytest.mark.asyncio
async def test_multi_tenant_ready_messages_flow(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    database = TenantDatabase(str(tmp_path / "tenant_ready.sqlite"))
    await database.initialize()
    monkeypatch.setattr(miniapp_api, "db", database)

    tenant = await database.get_or_create_tenant(500)
    # Create customer bot
    bot_id = await database.save_or_update_bot(tenant["id"], "+905551234567", "Sohbetci Kız", "session", 501)
    bot_file = Path(f"data/personas/bot_{bot_id}.json")
    if bot_file.exists():
        bot_file.unlink()

    try:
        # 1. Fetch ready messages (should auto-seed default AI messages)
        ready = await miniapp_api.get_bot_ready_messages(
            bot_id, current_tenant={"tenant_id": tenant["id"], "telegram_id": 500, "role": "owner"}
        )
        assert ready["bot_id"] == bot_id
        assert ready["bot_name"] == "Sohbetci Kız"
        assert len(ready["messages"]) >= 5
        assert not ready["is_baron"]

        # 2. Update ready messages (non-baron does not require 'Kızlar DM' suffix)
        new_messages = ["Grupta kimler var bakalım? 😊", "Akşam yayınına bekliyorum! 🔥"]
        saved = await miniapp_api.put_bot_ready_messages(
            bot_id,
            miniapp_api.BaronMessagesRequest(revision=ready["revision"], messages=new_messages),
            current_tenant={"tenant_id": tenant["id"], "telegram_id": 500, "role": "owner"}
        )
        assert saved["messages"] == new_messages
        assert saved["revision"] != ready["revision"]
    finally:
        if bot_file.exists():
            bot_file.unlink()
