#!/usr/bin/env python3
"""Run the panel with an isolated local SQLite database, never live sessions.

Build first: npm --prefix gavatcore-api/frontend run build
Run: .venv/bin/python scripts/development/run_web_panel.py
"""
import argparse
import asyncio
import os
from pathlib import Path
import secrets
import sys

ROOT = Path(__file__).resolve().parents[2]


def configure(data_dir: Path, is_live: bool = False) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "sessions").mkdir(exist_ok=True)
    env_updates = {
        "ENVIRONMENT": "production" if is_live else "development",
        "DEBUG": "false",
        "DATABASE_URL": f"sqlite+aiosqlite:///{data_dir / 'panel.sqlite3'}",
        "SESSION_STORAGE_PATH": str(data_dir / "sessions"),
        "PANEL_LOCAL_PREVIEW": "false" if is_live else "true",
        "JWT_SECRET_KEY": secrets.token_urlsafe(48),
        "SECRET_KEY": secrets.token_urlsafe(48),
    }
    if not is_live:
        env_updates.update({
            "STRIPE_SECRET_KEY": "sk_test_local_preview_disabled",
        })
    os.environ.update(env_updates)
    sys.path[:0] = [str(ROOT), str(ROOT / "gavatcore-api")]


async def seed() -> None:
    from datetime import datetime, timedelta
    from sqlalchemy import select
    from app.database.connection import create_tables, async_session_factory, engine
    from app.models.user import User
    from app.models.bot_instance import BotInstance
    from app.models.subscription import Subscription
    from app.services.auth_service import AuthService
    await create_tables()
    async with async_session_factory() as db:
        user = await db.scalar(select(User).where(User.username == "panel_local"))
        if user is None:
            user = User(username="panel_local", first_name="Operasyon Yöneticisi",
                        password_hash=AuthService().hash_password("local-panel-only"))
            db.add(user)
            await db.flush()
            sub = Subscription(
                user_id=user.id, plan_name="deluxe", plan_price=0,
                expires_at=datetime.utcnow() + timedelta(days=365),
                is_active=True, max_bots=20, max_coins=100000,
                payment_method="admin"
            )
            db.add(sub)
            # Only seed the real working Baron bot
            db.add(BotInstance(
                user_id=user.id,
                bot_name="Baron",
                bot_username="@SiyahKare",
                personality="baron",
                phone_number="+905325566496",
                session_file_path=str(ROOT / "sessions" / "_905325566496.session"),
                session_status="active",
                is_active=True,
                is_online=True,
                reply_mode="hybrid",
                config='{"live": true}'
            ))
            await db.commit()
        else:
            sub = await db.scalar(select(Subscription).where(
                Subscription.user_id == user.id, Subscription.is_active == True
            ))
            if sub is None:
                sub = Subscription(
                    user_id=user.id, plan_name="deluxe", plan_price=0,
                    expires_at=datetime.utcnow() + timedelta(days=365),
                    is_active=True, max_bots=20, max_coins=100000,
                    payment_method="admin"
                )
                db.add(sub)
            
            # Remove dummy / non-baron bots
            dummy_bots = (await db.execute(select(BotInstance).where(
                BotInstance.user_id == user.id, BotInstance.personality != "baron"
            ))).scalars().all()
            for dbot in dummy_bots:
                await db.delete(dbot)

            baron_bot = await db.scalar(select(BotInstance).where(
                BotInstance.user_id == user.id, BotInstance.personality == "baron"
            ))
            if baron_bot is None:
                db.add(BotInstance(
                    user_id=user.id,
                    bot_name="Baron",
                    bot_username="@SiyahKare",
                    personality="baron",
                    phone_number="+905325566496",
                    session_file_path=str(ROOT / "sessions" / "_905325566496.session"),
                    session_status="active",
                    is_active=True,
                    is_online=True,
                    reply_mode="hybrid",
                    config='{"live": true}'
                ))
            else:
                baron_bot.bot_username = "@SiyahKare"
                baron_bot.phone_number = "+905325566496"
            await db.commit()
    await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18082)
    parser.add_argument("--data-dir", type=Path, default=ROOT / ".local" / "web-panel")
    parser.add_argument("--live", action="store_true", default=True, help="Run in live operation mode")
    args = parser.parse_args()
    if not (ROOT / "gavatcore-api/frontend/dist/index.html").is_file():
        parser.error("Run npm --prefix gavatcore-api/frontend run build first")
    configure(args.data_dir.resolve(), is_live=args.live)
    asyncio.run(seed())
    import uvicorn
    print(f"Panel: http://127.0.0.1:{args.port}/panel/\nCanlı panel: panel_local / local-panel-only (Mod: {'Canlı' if args.live else 'Önizleme'})", flush=True)
    uvicorn.run("app.main:app", host="127.0.0.1", port=args.port)
