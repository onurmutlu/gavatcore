import asyncio

import aiosqlite

from core.tenant_models import TenantDatabase


def test_super_admin_role_and_pending_bot_session(tmp_path):
    async def run():
        database = TenantDatabase(str(tmp_path / "tenants.sqlite"))
        await database.initialize()
        tenant = await database.get_or_create_tenant(656271026, "SiyahKare", "Baron")
        assert not await database.is_super_admin(656271026, tenant["id"])
        async with aiosqlite.connect(database.db_path) as connection:
            await connection.execute(
                "UPDATE tenants SET role = 'super_admin' WHERE id = ?", (tenant["id"],)
            )
            await connection.execute(
                """INSERT INTO tenant_bots
                   (tenant_id, phone, bot_name, telegram_user_id, is_active)
                   VALUES (?, ?, ?, ?, 0)""",
                (tenant["id"], "+905325566496", "Asil Baron", 656271026),
            )
            await connection.commit()
        assert await database.is_super_admin(656271026, tenant["id"])
        assert not await database.is_super_admin(656271026, tenant["id"] + 1)
        bot_id = await database.save_or_update_bot(
            tenant["id"], "+905325566496", "Asil Baron", "authorized-session", 656271026
        )
        bot = await database.get_bot_by_id(bot_id, tenant["id"])
        assert bot["is_active"] == 1
        assert bot["session_string"] == "authorized-session"
        assert bot["bot_sub_expires_at"] is not None

    asyncio.run(run())
