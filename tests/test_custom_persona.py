from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from apis import miniapp_api
from core.tenant_models import TenantDatabase
from launchers import tenant_bot_worker


@pytest.mark.asyncio
async def test_persona_roundtrip_isolated_by_tenant_and_bot(tmp_path, monkeypatch):
    database = TenantDatabase(str(tmp_path / "persona.db"))
    await database.initialize()
    monkeypatch.setattr(miniapp_api, "db", database)
    owners = [await database.get_or_create_tenant(uid) for uid in (101, 202)]
    bots = [await database.save_or_update_bot(
        owners[i]["id"], f"+1000000000{i}", "Account", f"session-{i}", 1000 + i
    ) for i in range(2)]
    same_tenant_bot = await database.save_or_update_bot(
        owners[0]["id"], "+10000000009", "Other account", "session-9", 1009
    )
    actor = {"tenant_id": owners[0]["id"], "telegram_id": 101, "role": "owner"}
    prompt = "Sen Ceren'sin.\nSarı saçlısın. Samimi ve esprili konuş."
    result = await miniapp_api.update_dm_settings(
        bots[0], miniapp_api.DMSettingsRequest(custom_prompt=f"  {prompt}  "), actor
    )
    assert result["settings"]["custom_prompt"] == prompt
    assert result["settings"]["character_id"] == "custom"
    assert (await miniapp_api.get_dm_settings(bots[0], actor))["settings"]["custom_prompt"] == prompt
    for other in (bots[1], same_tenant_bot):
        assert (await database.get_bot_dm_settings(other))["custom_prompt"] == ""
    with pytest.raises(HTTPException) as foreign:
        await miniapp_api.update_dm_settings(bots[1], miniapp_api.DMSettingsRequest(custom_prompt=prompt), actor)
    assert foreign.value.status_code == 404
    with pytest.raises(HTTPException) as viewer:
        await miniapp_api.update_dm_settings(bots[0], miniapp_api.DMSettingsRequest(custom_prompt=prompt), {**actor, "role": "viewer"})
    assert viewer.value.status_code == 403
    await miniapp_api.update_dm_settings(bots[0], miniapp_api.DMSettingsRequest(custom_prompt=""), actor)
    assert (await database.get_bot_dm_settings(bots[0]))["custom_prompt"] == ""


def test_persona_length_limit():
    assert len(miniapp_api.DMSettingsRequest(custom_prompt="x" * 4000).custom_prompt) == 4000
    with pytest.raises(ValidationError):
        miniapp_api.DMSettingsRequest(custom_prompt="x" * 4001)


@pytest.mark.asyncio
async def test_worker_reads_latest_custom_persona_for_each_reply(tmp_path, monkeypatch):
    database = TenantDatabase(str(tmp_path / "worker.db"))
    await database.initialize()
    monkeypatch.setattr(tenant_bot_worker, "load_enabled_bot", AsyncMock(return_value={
        "gpt_addon_expires_at": (datetime.utcnow() + timedelta(days=1)).isoformat()
    }))
    monkeypatch.setattr(tenant_bot_worker, "DM_DELAY_SECONDS", 0)
    worker = tenant_bot_worker.InboundDMWorker(SimpleNamespace(), 9, database)
    worker.grok = SimpleNamespace(is_configured=True, generate_reply=AsyncMock(return_value="Merhaba"))
    event = SimpleNamespace(raw_text="Selam", respond=AsyncMock())
    for prompt in ("Sen Ceren'sin. Sarı saçlısın.", "Sen Deniz'sin. Kısa ve esprili konuş."):
        await database.update_bot_dm_settings(
            bot_id=9, is_enabled=True, welcome_message="Merhaba", rules_json="[]",
            character_id="custom", custom_prompt=prompt, gpt_enabled=True,
        )
        worker.replies[700].clear()
        await worker.respond_after_delay(700, event)
        assert worker.grok.generate_reply.call_args.kwargs["system_prompt"] == prompt
    assert event.respond.await_count == 2
