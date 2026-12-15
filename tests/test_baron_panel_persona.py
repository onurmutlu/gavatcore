from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import aiosqlite
import pytest

from core.tenant_models import TenantDatabase
from launchers.asil_baron_dm_worker import load_panel_persona
from services.telegram.asil_baron.dm import AsilBaronDMHandler


def test_published_persona_fits_panel():
    prompt = (Path(__file__).resolve().parents[1] / "data/personas/baron_panel_prompt.txt").read_text()
    assert 2000 < len(prompt.strip()) <= 4000
    assert "ASİL BARON" in prompt


@pytest.mark.asyncio
async def test_panel_loader_exact_tenant_account_and_live_changes(tmp_path):
    database = TenantDatabase(str(tmp_path / "persona.db"))
    await database.initialize()
    owner = await database.get_or_create_tenant(100)
    other = await database.get_or_create_tenant(200)
    bot = await database.save_or_update_bot(owner["id"], "+10000000000", "Baron", "session", 777)
    async with aiosqlite.connect(database.db_path) as connection:
        await connection.execute("UPDATE tenants SET role='super_admin' WHERE id=?", (owner["id"],))
        await connection.commit()
    for prompt in ("Baron birinci persona", "Güncellenmiş persona", ""):
        await database.update_bot_dm_settings(bot, True, "", "[]", "custom", prompt, True)
        assert await load_panel_persona(Path(database.db_path), bot, owner["id"]) == prompt
    with pytest.raises(RuntimeError):
        await load_panel_persona(Path(database.db_path), bot, other["id"])
    with pytest.raises(RuntimeError):
        await load_panel_persona(Path(database.db_path), bot + 1, owner["id"])


@pytest.mark.asyncio
async def test_generation_uses_panel_not_file_and_fails_closed():
    handler = object.__new__(AsilBaronDMHandler)
    handler.config = {"persona_loader": AsyncMock(side_effect=["Yeni Baron", "Yeni Ceren", "", RuntimeError("unavailable")])}
    handler.prompt = "ESKI DOSYA PROMPTU"
    handler.templates = ["ESKI SABLON"]
    handler.ai_provider = "grok"
    handler.grok_only = True
    handler.openai = None
    handler.grok = SimpleNamespace(is_configured=True, generate_reply=AsyncMock(return_value=""))
    for expected in ("Yeni Baron", "Yeni Ceren", "Gelen özel mesaja kısa, açık ve nazik yanıt ver."):
        await handler._generate(55, "Merhaba")
        actual = handler.grok.generate_reply.call_args.kwargs["system_prompt"]
        assert actual.startswith(expected)
        assert "ESKI" not in actual
    assert await handler._generate(55, "Merhaba") is None
    assert handler.grok.generate_reply.await_count == 3
