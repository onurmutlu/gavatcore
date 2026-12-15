#!/usr/bin/env python3
"""
🔥 GAVATCORE TELETHON USERBOT SYSTEM 🔥
Production-grade multi-session userbot manager
Author: GavatCore Team
Version: 3.0
"""

import asyncio
import inspect
import logging
import os
import signal
import sys
from datetime import datetime
from typing import Any, Dict, List, Optional

import structlog

# GavatCore imports
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from userbot_session import UserbotSession
from utils.config_manager import ConfigManager
from utils.health_monitor import HealthMonitor

try:
    from ai_reactor.trigger_engine import AITriggerEngine
except ImportError:
    AITriggerEngine = None

# Configure structured logging
structlog.configure(
    processors=[structlog.processors.TimeStamper(fmt="iso"), structlog.dev.ConsoleRenderer()],
    wrapper_class=structlog.make_filtering_bound_logger(20),
    context_class=dict,
    logger_factory=structlog.WriteLoggerFactory(),
    cache_logger_on_first_use=True,
)

logger = structlog.get_logger("gavatcore.main")

# Legacy command-handler compatibility.  The production ASIL BARON process uses
# ``asil_baron_launcher.py``; these helpers remain for older integrations and
# their tests without opening database connections during module import.
redis = None
mongo_db = None
stats = {
    "start_time": datetime.now(),
    "messages_processed": 0,
    "contacts_added": 0,
    "errors_encountered": 0,
    "cleanup_runs": 0,
}


async def add_contact_with_fallback(bot, user):
    """Load the legacy contact helper only when it is actually requested."""
    from utilities.contact_utils import add_contact_with_fallback as implementation

    return await implementation(bot, user)


async def quick_cleanup():
    """Load the legacy cleanup helper only when it is actually requested."""
    from utilities.contact_utils import quick_cleanup as implementation

    return await implementation()


async def test_connections() -> bool:
    """Check configured Redis and MongoDB clients without creating new ones."""
    try:
        if redis is None or mongo_db is None:
            return False
        await redis.ping()
        await mongo_db.command("ping")
        return True
    except Exception as exc:
        logger.warning("connection_check_failed", error=str(exc))
        return False


test_connections.__test__ = False


async def handle_reply(event) -> None:
    """Handle legacy reply-based contact requests."""
    text = str(getattr(event, "raw_text", "") or "").casefold()
    keywords = ("dm", "özelden", "ozelden", "mesaj at", "yaz bana")
    if not getattr(event, "is_reply", False) or not any(keyword in text for keyword in keywords):
        return

    stats["messages_processed"] += 1
    try:
        user = await event.get_sender()
        result = add_contact_with_fallback(getattr(event, "client", None), user)
        if inspect.isawaitable(result):
            result = await result
        stats["contacts_added"] += 1
        await event.respond(result)
    except Exception as exc:
        stats["errors_encountered"] += 1
        logger.warning("legacy_reply_handler_failed", error=str(exc))
        await event.respond("İşlem sırasında bir hata oluştu, lütfen tekrar dene.")


async def handle_stats_command(event) -> None:
    """Return the small legacy runtime counter set."""
    uptime = datetime.now() - stats["start_time"]
    await event.respond(
        "📊 GavatCore İstatistikleri\n"
        f"Çalışma süresi: {str(uptime).split('.')[0]}\n"
        f"İşlenen mesaj: {stats['messages_processed']}\n"
        f"Eklenen kişi: {stats['contacts_added']}\n"
        f"Hata: {stats['errors_encountered']}\n"
        f"Cleanup: {stats['cleanup_runs']}"
    )


async def handle_cleanup_command(event) -> None:
    """Run the legacy cleanup command with async/sync implementation support."""
    await event.respond("🧹 cleanup başlatılıyor...")
    try:
        result = quick_cleanup()
        if inspect.isawaitable(result):
            result = await result
        if result.get("success"):
            stats["cleanup_runs"] += 1
            await event.respond(
                "✅ Cleanup Tamamlandı\n" f"Silinen oturum: {result.get('sessions_deleted', 0)}"
            )
        else:
            stats["errors_encountered"] += 1
            await event.respond(f"❌ Cleanup başarısız: {result.get('error', 'bilinmeyen hata')}")
    except Exception as exc:
        stats["errors_encountered"] += 1
        await event.respond(f"❌ Cleanup başarısız: {exc}")


def signal_handler(signum, frame) -> None:
    """Compatibility signal handler used by the legacy entry point."""
    logger.info("shutdown_signal_received", signal=signum)
    sys.exit(0)


class GavatCoreUserbotManager:
    """
    🎯 GAVATCORE USERBOT MANAGER

    Manages multiple Telegram userbot sessions with different roles:
    - @gawatbaba: System admin, commands, coin control
    - @yayincilara: GPT persona, user interactions
    - @xxxgeisha: Dominant AI, group replies, DM responses
    """

    def __init__(self):
        self.config = ConfigManager()
        self.sessions: Dict[str, UserbotSession] = {}
        self.health_monitor = HealthMonitor()
        self.running = False

        # Bot configurations
        self.bot_configs = {
            "asilbaron": {
                "username": "SiyahKare",
                "expected_username": self.config.get("ASILBARON_EXPECTED_USERNAME", "SiyahKare"),
                "phone": self.config.get("ASILBARON_PHONE", ""),
                "session_path": self.config.get(
                    "ASILBARON_SESSION_PATH", "sessions/asilbaron.session"
                ),
                "persona_file": "data/personas/asil_baron.json",
                "role": "inbound_dm_ai",
                "handlers": ["asil_baron_dm_handler"],
                "gpt_enabled": True,
                "reply_mode": "hybrid",
                "auto_reply": self.config.get("ASILBARON_DM_ENABLED", True),
                "require_opt_in": self.config.get("ASILBARON_DM_REQUIRE_OPT_IN", False),
                "hybrid_mode": self.config.get("ASILBARON_HYBRID_MODE", True),
                "scheduler_enabled": False,
                "description": "👑 ASİL BARON AI - Inbound DM replies only",
            },
            "gawatbaba": {
                "username": "gawatbaba",
                "phone": "+447832134241",
                "role": "admin",
                "handlers": ["admin_handler", "coin_handler"],
                "gpt_enabled": False,
                "reply_mode": "manual",
                "auto_reply": False,
                "scheduler_enabled": False,
                "description": "🔥 System Admin - Commands & Control",
            },
            "yayincilara": {
                "username": "yayincilara",
                "phone": self.config.get("YAYINCILARA_PHONE", "+90XXXXXXXXXX"),
                "role": "gpt_persona",
                "handlers": ["gpt_handler", "common_handler"],
                "gpt_enabled": True,
                "reply_mode": "hybrid",
                "auto_reply": True,
                "scheduler_enabled": True,
                "scheduler_interval": 300,  # 5 minutes
                "description": "🎮 GPT Persona - Yarı-Rus Gaming Girl",
            },
            "xxxgeisha": {
                "username": "xxxgeisha",
                "phone": self.config.get("XXXGEISHA_PHONE", "+90YYYYYYYYY"),
                "role": "dominant_ai",
                "handlers": ["gpt_handler", "seduction_handler"],
                "gpt_enabled": True,
                "reply_mode": "manualplus",
                "auto_reply": True,
                "scheduler_enabled": True,
                "scheduler_interval": 420,  # 7 minutes
                "description": "🌸 Dominant AI - Sexy & Sophisticated",
            },
        }

        # Initialize AI Trigger Engine (AI Reactor)
        self.trigger_engine = None
        if AITriggerEngine is not None:
            try:
                self.trigger_engine = AITriggerEngine()
                logger.info("🧠 AI Trigger Engine (AI Reactor) initialized")
            except Exception as e:
                logger.warning("ai_trigger_engine_init_failed", error=str(e))

        # Inject trigger engine into bot configs
        for bot_config in self.bot_configs.values():
            bot_config["trigger_engine"] = self.trigger_engine
            bot_config["ai_trigger_enabled"] = self.config.get("AI_TRIGGER_ENABLED", True)

    def get_trigger_engine(self):
        """Return the active AI Trigger Engine instance"""
        return self.trigger_engine

    def get_trigger_stats(self, user_id: Optional[str] = None) -> Dict[str, Any]:
        """Get AI Trigger Engine stats"""
        if not self.trigger_engine:
            return {"status": "inactive", "error": "AI Trigger Engine not initialized"}
        if user_id:
            return self.trigger_engine.get_user_stats(user_id)
        return {
            "status": "active",
            "active_profiles": len(self.trigger_engine.user_profiles),
            "active_triggers": sum(len(t) for t in self.trigger_engine.active_triggers.values()),
            "mood_history_users": len(self.trigger_engine.mood_history),
        }

    async def initialize_sessions(self):
        """Initialize all userbot sessions"""
        logger.info("🚀 Initializing GavatCore userbot sessions...")

        for bot_name, config in self.bot_configs.items():
            try:
                logger.info(
                    f"📱 Setting up {bot_name} session...",
                    username=config["username"],
                    role=config["role"],
                )

                session = UserbotSession(
                    bot_name=bot_name, config=config, health_monitor=self.health_monitor
                )

                await session.initialize()
                self.sessions[bot_name] = session

                logger.info(
                    f"✅ {bot_name} session initialized successfully",
                    bot=bot_name,
                    phone=config["phone"],
                )

            except Exception as e:
                logger.error(
                    f"❌ Failed to initialize {bot_name}: {str(e)}", bot=bot_name, error=str(e)
                )
                continue

        if not self.sessions:
            raise RuntimeError("❌ No userbot sessions could be initialized!")

        logger.info(
            f"🎉 {len(self.sessions)} userbot sessions ready!",
            active_bots=list(self.sessions.keys()),
        )

    async def start_all_sessions(self):
        """Start all userbot sessions concurrently"""
        logger.info("🔥 Starting all userbot sessions...")

        # Create startup tasks
        startup_tasks = []
        for bot_name, session in self.sessions.items():
            task = asyncio.create_task(session.start(), name=f"start_{bot_name}")
            startup_tasks.append(task)

        # Wait for all sessions to start
        results = await asyncio.gather(*startup_tasks, return_exceptions=True)

        # Check results
        successful_starts = 0
        for i, (bot_name, result) in enumerate(zip(self.sessions.keys(), results)):
            if isinstance(result, Exception):
                logger.error(
                    f"❌ {bot_name} startup failed: {result}", bot=bot_name, error=str(result)
                )
            else:
                successful_starts += 1
                logger.info(f"✅ {bot_name} started successfully", bot=bot_name)

        logger.info(f"📊 Startup complete: {successful_starts}/{len(self.sessions)} sessions active")
        return successful_starts > 0

    async def stop_all_sessions(self):
        """Gracefully stop all sessions"""
        logger.info("🛑 Stopping all userbot sessions...")

        stop_tasks = []
        for bot_name, session in self.sessions.items():
            task = asyncio.create_task(session.stop(), name=f"stop_{bot_name}")
            stop_tasks.append(task)

        # Wait for all to stop
        await asyncio.gather(*stop_tasks, return_exceptions=True)

        self.sessions.clear()
        logger.info("✅ All sessions stopped successfully")

    async def health_check_loop(self):
        """Continuous health monitoring"""
        while self.running:
            try:
                await self.health_monitor.check_all_sessions(self.sessions)
                await asyncio.sleep(30)  # Check every 30 seconds
            except Exception as e:
                logger.error(f"Health check error: {e}")
                await asyncio.sleep(60)  # Wait longer on error

    async def run(self):
        """Main execution loop"""
        self.running = True

        try:
            # Initialize sessions
            await self.initialize_sessions()

            # Start all sessions
            if not await self.start_all_sessions():
                raise RuntimeError("Failed to start any userbot sessions!")

            # Start health monitoring
            health_task = asyncio.create_task(self.health_check_loop())

            logger.info("🎯 GavatCore Userbot System is running!")
            logger.info("🔥 Available bots:")
            for bot_name, config in self.bot_configs.items():
                if bot_name in self.sessions:
                    logger.info(f"   {config['description']}", bot=bot_name)

            logger.info("Press Ctrl+C to stop...")

            # Keep running until interrupted
            try:
                while self.running:
                    await asyncio.sleep(1)
            except asyncio.CancelledError:
                logger.info("🛑 Shutdown signal received")

        except KeyboardInterrupt:
            logger.info("🛑 Keyboard interrupt received")
        except Exception as e:
            logger.error(f"💥 Fatal error: {e}")
        finally:
            self.running = False

            # Cancel health task
            if "health_task" in locals():
                health_task.cancel()
                try:
                    await health_task
                except asyncio.CancelledError:
                    pass

            # Stop all sessions
            await self.stop_all_sessions()

    def setup_signal_handlers(self):
        """Setup graceful shutdown handlers"""

        def signal_handler(signum, frame):
            logger.info(f"🔔 Received signal {signum}")
            self.running = False

            # Get current event loop
            try:
                loop = asyncio.get_running_loop()
                # Schedule graceful shutdown
                for task in asyncio.all_tasks(loop):
                    task.cancel()
            except RuntimeError:
                pass

        signal.signal(signal.SIGINT, signal_handler)
        signal.signal(signal.SIGTERM, signal_handler)


async def main():
    """Application entry point"""
    print(
        """
🔥═══════════════════════════════════════════════════════════════🔥
        🚀 GAVATCORE TELETHON USERBOT SYSTEM v3.0 🚀
🔥═══════════════════════════════════════════════════════════════🔥
        🔥 GawatBaba - System Admin & Control
        🎮 Yayıncı Lara - GPT Gaming Persona  
        🌸 XXXGeisha - Dominant AI Seductress
        🧠 AI Reactor - AITriggerEngine v2.0 (Integrated)
🔥═══════════════════════════════════════════════════════════════🔥
    """
    )

    manager = GavatCoreUserbotManager()
    manager.setup_signal_handlers()

    try:
        await manager.run()
    except KeyboardInterrupt:
        logger.info("👋 GavatCore shutting down...")
    except Exception as e:
        logger.error(f"💥 Unexpected error: {e}")
        sys.exit(1)


if __name__ == "__main__":
    # Set proper event loop policy for Windows
    if sys.platform.startswith("win"):
        asyncio.set_event_loop_policy(asyncio.WindowsProactorEventLoopPolicy())

    # Run the application
    asyncio.run(main())
