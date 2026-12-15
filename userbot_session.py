#!/usr/bin/env python3
"""
📱 GAVATCORE USERBOT SESSION MANAGER
Individual session management for each bot
"""

import asyncio
import logging
import os
from pathlib import Path
from typing import Any, Dict, Optional, cast

import structlog
from telethon import TelegramClient
from telethon.sessions import SQLiteSession, StringSession

logging.getLogger("telethon").setLevel(logging.WARNING)
logging.getLogger("telethon.client.updates").setLevel(logging.WARNING)

logger = structlog.get_logger("gavatcore.session")


class UserbotSession:
    """Individual userbot session manager"""

    def __init__(self, bot_name: str, config: Dict[str, Any], health_monitor: Any):
        self.bot_name = bot_name
        self.config = config
        self.health_monitor = health_monitor
        self.client: Optional[TelegramClient] = None
        self.handler_instances = []
        self._process_lock = None
        self.is_running = False

        # Session file path
        self.session_path = config.get("session_path") or f"sessions/{bot_name}.session"

        # Ensure sessions directory exists
        os.makedirs("sessions", exist_ok=True)

    async def initialize(self, transient_session: bool = False):
        """Initialize Telegram client"""
        try:
            logger.info(f"🔧 Initializing {self.bot_name} session...")

            if not transient_session:
                self.acquire_process_lock()

            # Get Telegram credentials from environment
            from utils.config_manager import ConfigManager

            config_manager = ConfigManager()

            api_id = config_manager.get("TELEGRAM_API_ID")
            api_hash = config_manager.get("TELEGRAM_API_HASH")

            if not api_id or not api_hash:
                raise ValueError("Telegram API credentials not found in environment")

            session = self.session_path
            if transient_session:
                sqlite_session = SQLiteSession(self.session_path)
                try:
                    serialized = StringSession.save(sqlite_session)
                finally:
                    sqlite_session.close()
                if not serialized:
                    raise RuntimeError("Yetkilendirilmiş Telegram session bulunamadı")
                session = StringSession(serialized)

            # Create Telegram client. Transient sessions let read-only maintenance
            # commands run while the long-lived bot owns the SQLite session file.
            self.client = TelegramClient(
                session=session,
                api_id=int(api_id),
                api_hash=api_hash,
                device_model=f"GavatCore-{self.bot_name}",
                system_version="Ubuntu 22.04",
                app_version="3.0",
                lang_code="tr",
                system_lang_code="tr",
            )

            logger.info(f"✅ {self.bot_name} client initialized")

        except Exception as e:
            if not transient_session:
                self.release_process_lock()
            logger.error(f"❌ Failed to initialize {self.bot_name}: {str(e)}")
            raise

    async def start(self):
        """Start the userbot session"""
        try:
            if not self.client:
                raise RuntimeError(f"{self.bot_name} client not initialized")

            logger.info(f"🚀 Starting {self.bot_name} session...")

            # Connect to Telegram
            await self.client.connect()

            # Check if already authorized
            if not await self.client.is_user_authorized():
                logger.info(f"📱 {self.bot_name} requires phone authorization")
                await self._handle_authorization()

            # Start with the configured phone when first-time authorization is
            # needed. Telethon reuses the session without prompting afterwards.
            await cast(Any, self.client.start)(phone=self.config.get("phone") or None)

            # A session file grants account-level access. Refuse to run if it
            # belongs to a different Telegram username than configured.
            expected_username = (self.config.get("expected_username") or "").lstrip("@").lower()
            if expected_username:
                me = await self.client.get_me()
                actual_username = (getattr(me, "username", None) or "").lower()
                if actual_username != expected_username:
                    await cast(Any, self.client.disconnect)()
                    raise RuntimeError(
                        f"Session account mismatch for {self.bot_name}: "
                        f"expected @{expected_username}, got @{actual_username or 'none'}"
                    )

            # Setup event handlers
            self._setup_handlers()

            self.is_running = True
            logger.info(f"✅ {self.bot_name} session started successfully")

            # Keep session alive
            await self._keep_alive()

        except Exception as e:
            await self.disconnect()
            self.release_process_lock()
            logger.error(f"❌ Failed to start {self.bot_name}: {str(e)}")
            raise

    def acquire_process_lock(self) -> None:
        """Prevent two canonical launchers from opening the same session file."""
        if self._process_lock:
            return
        try:
            import fcntl
        except ImportError:
            return

        lock_directory = Path("data/runtime")
        lock_directory.mkdir(parents=True, exist_ok=True)
        lock_path = lock_directory / f"{Path(self.session_path).name}.lock"
        handle = lock_path.open("a+", encoding="utf-8")
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            handle.close()
            raise RuntimeError(
                f"Bu Telegram session başka bir GavatCore sürecinde açık: {self.session_path}"
            ) from error
        handle.seek(0)
        handle.truncate()
        handle.write(str(os.getpid()))
        handle.flush()
        self._process_lock = handle

    def release_process_lock(self) -> None:
        if not self._process_lock:
            return
        try:
            import fcntl

            fcntl.flock(self._process_lock.fileno(), fcntl.LOCK_UN)
        finally:
            self._process_lock.close()
            self._process_lock = None

    async def disconnect(self) -> None:
        """Close Telethon without writing state from a never-connected client."""
        if not self.client:
            return
        if self.client.is_connected():
            await cast(Any, self.client.disconnect)()
        else:
            session = getattr(self.client, "session", None)
            if session is not None and hasattr(session, "close"):
                session.close()

    async def _handle_authorization(self):
        """Handle phone authorization process"""
        try:
            phone = self.config.get("phone")
            if not phone:
                raise ValueError(f"Phone number not configured for {self.bot_name}")

            logger.warning(f"⚠️ {self.bot_name} requires manual authorization")
            logger.warning("Use the interactive terminal; never share the code in chat")

        except Exception as e:
            logger.error(f"❌ Authorization failed for {self.bot_name}: {str(e)}")
            raise

    def _setup_handlers(self):
        """Setup event handlers based on bot role"""
        try:
            if not self.client:
                raise RuntimeError("Client not initialized")

            role = self.config.get("role", "unknown")
            handlers = self.config.get("handlers", [])

            logger.info(f"🎭 Setting up handlers for {self.bot_name}", role=role, handlers=handlers)

            # Import and setup handlers based on role
            if "admin_handler" in handlers:
                self._setup_admin_handlers()

            if "gpt_handler" in handlers:
                self._setup_gpt_handlers()

            if "common_handler" in handlers:
                self._setup_common_handlers()

            if "coin_handler" in handlers:
                self._setup_coin_handlers()

            if "asil_baron_dm_handler" in handlers:
                self._setup_asil_baron_dm_handlers()

            if "asil_baron_group_handler" in handlers:
                self._setup_asil_baron_group_handlers()

            logger.info(f"✅ Handlers setup complete for {self.bot_name}")

        except Exception as e:
            logger.error(f"❌ Handler setup failed for {self.bot_name}: {str(e)}")
            raise

    def _setup_admin_handlers(self):
        """Setup admin command handlers"""
        if not self.client:
            return

        try:
            from handlers.admin_handler import AdminHandler

            trigger_engine = self.config.get("trigger_engine")
            admin_handler = AdminHandler(
                self.client, self.bot_name, self.config, trigger_engine=trigger_engine
            )
            admin_handler.register_handlers()
            self.handler_instances.append(admin_handler)

            logger.info(f"✅ Admin handlers registered for {self.bot_name}")

        except Exception as e:
            logger.error(f"❌ Admin handler setup error: {e}")

    def _setup_gpt_handlers(self):
        """Setup GPT response handlers"""
        if not self.client:
            return

        try:
            from handlers.gpt_handler import GPTHandler

            trigger_engine = self.config.get("trigger_engine")
            gpt_handler = GPTHandler(
                self.client, self.bot_name, self.config, trigger_engine=trigger_engine
            )
            gpt_handler.register_handlers()
            self.handler_instances.append(gpt_handler)

            logger.info(f"✅ GPT handlers registered for {self.bot_name}")

        except Exception as e:
            logger.error(f"❌ GPT handler setup error: {e}")

    def _setup_common_handlers(self):
        """Setup common event handlers"""
        if not self.client:
            return

        try:
            from handlers.common_handler import CommonHandler

            common_handler = CommonHandler(self.client, self.bot_name, self.config)
            common_handler.register_handlers()

            logger.info(f"✅ Common handlers registered for {self.bot_name}")

        except Exception as e:
            logger.error(f"❌ Common handler setup error: {e}")

    def _setup_coin_handlers(self):
        """Setup coin system handlers"""
        if not self.client:
            return

        try:
            from telethon import events

            from utils.coin_checker import CoinChecker

            coin_checker = CoinChecker()

            @self.client.on(events.NewMessage(pattern=r"^/balance$"))
            async def cmd_balance(event):
                try:
                    balance_data = await coin_checker.check_user_balance(event.sender_id)

                    if balance_data.get("success"):
                        balance_msg = f"""
💰 **COIN BAKİYELERİ**

👤 **Kullanıcı ID**: {balance_data['user_id']}
💎 **Bakiye**: {balance_data['balance']} {balance_data['currency']}
🎯 **Seviye**: {balance_data['tier'].upper()}
📊 **Durum**: {balance_data['status'].upper()}

⏰ **Son Güncelleme**: {balance_data['last_update'][:16]}
                        """
                        await event.respond(balance_msg)
                    else:
                        await event.respond("❌ Bakiye bilgisi alınamadı.")

                except Exception as e:
                    logger.error(f"❌ Balance command error: {e}")
                    await event.respond("❌ Bir hata oluştu.")

            logger.info(f"✅ Coin handlers registered for {self.bot_name}")

        except Exception as e:
            logger.error(f"❌ Coin handler setup error: {e}")

    def _setup_asil_baron_dm_handlers(self):
        """Register the inbound-only ASİL BARON DM engine."""
        if not self.client:
            return

        try:
            from services.telegram.asil_baron import AsilBaronDMHandler

            handler = AsilBaronDMHandler(self.client, self.bot_name, self.config)
            handler.register_handlers()
            self.handler_instances.append(handler)
            logger.info("✅ ASİL BARON DM handler registered")
        except Exception as e:
            logger.error(f"❌ ASİL BARON DM handler setup error: {e}")

    def _setup_asil_baron_group_handlers(self):
        """Register the ASİL BARON group mention and chat reply engine."""
        if not self.client:
            return

        try:
            from services.telegram.asil_baron import AsilBaronGroupHandler

            handler = AsilBaronGroupHandler(self.client, self.bot_name, self.config)
            handler.register_handlers()
            self.handler_instances.append(handler)
            logger.info("✅ ASİL BARON group handler registered")
        except Exception as e:
            logger.error(f"❌ ASİL BARON group handler setup error: {e}")

    async def _keep_alive(self):
        """Keep the session alive"""
        try:
            while self.is_running:
                await asyncio.sleep(60)  # Check every minute

                # Health check
                if self.client and not self.client.is_connected():
                    logger.warning(f"⚠️ {self.bot_name} disconnected, reconnecting...")
                    await self.client.connect()

        except asyncio.CancelledError:
            logger.info(f"🛑 {self.bot_name} keep-alive cancelled")
        except Exception as e:
            logger.error(f"❌ Keep-alive error for {self.bot_name}: {str(e)}")

    async def stop(self):
        """Stop the session gracefully"""
        try:
            logger.info(f"🛑 Stopping {self.bot_name} session...")

            self.is_running = False

            await self.disconnect()

            self.release_process_lock()

            logger.info(f"✅ {self.bot_name} session stopped")

        except Exception as e:
            logger.error(f"❌ Error stopping {self.bot_name}: {str(e)}")

    def get_status(self) -> Dict[str, Any]:
        """Get session status"""
        return {
            "bot_name": self.bot_name,
            "is_running": self.is_running,
            "is_connected": self.client.is_connected() if self.client else False,
            "role": self.config.get("role"),
            "phone": self.config.get("phone"),
            "session_file": self.session_path,
        }
