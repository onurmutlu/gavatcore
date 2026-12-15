from infrastructure.config.logger import get_logger

#!/usr/bin/env python3
"""
🤖 BOT LAUNCHER SERVICE
Automatic userbot instance creation and management
"""

import os
import sys
import signal
import json
import asyncio
import subprocess
from pathlib import Path
from datetime import datetime
from typing import Dict, Any, Optional, List
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.core.config import settings, get_subscription_limits
from app.core.exceptions import BotInstanceError, ValidationError
from app.models.user import User
from app.models.subscription import Subscription
from app.models.bot_instance import BotInstance
import structlog

logger = structlog.get_logger("gavatcore.bot_launcher")
ROOT = Path(__file__).resolve().parents[3]
_running_processes: Dict[int, Any] = {}


class BotLauncherService:
    """Service for launching and managing bot instances"""
    
    def __init__(self) -> None:
        self.session_storage_path = Path(settings.SESSION_STORAGE_PATH)
        self.session_storage_path.mkdir(exist_ok=True)
        
        # Bot personality configurations
        self.personalities = {
            "baron": {
                "display_name": "Baron",
                "reply_mode": "hybrid",
                "description": "Elit, karizmatik ve otoriter iş insanı persona",
                "default_triggers": ["baron", "merhaba", "selam", "iş", "proje", "teklif"],
                "persona_file": "baron.json"
            },
            "gawatbaba": {
                "display_name": "GawatBaba",
                "reply_mode": "manual",
                "description": "Sokak zekâlı, karizmatik ve flörtöz gece rehberi",
                "default_triggers": ["merhaba", "selam", "gece", "eğlence", "flört"],
                "persona_file": "babagavat.json"
            },
            "yayincilara": {
                "display_name": "Yayıncı Lara", 
                "reply_mode": "hybrid",
                "description": "Gaming persona, Türkçe-Rusça mix",
                "default_triggers": ["oyun", "stream", "канал"],
                "persona_file": "yayincilara.json"
            },
            "xxxgeisha": {
                "display_name": "XXX Geisha",
                "reply_mode": "manualplus", 
                "description": "Seductive AI, sophisticated responses",
                "default_triggers": ["tatlım", "canım", "darling"],
                "persona_file": "xxxgeisha.json"
            }
        }
    
    async def create_bot_instance(
        self,
        user: User,
        subscription: Subscription,
        personality: str = "baron",
        phone_number: Optional[str] = None,
        custom_name: Optional[str] = None,
        reply_mode: Optional[str] = None,
        db: Optional[AsyncSession] = None
    ) -> BotInstance:
        """Create a new bot instance for user"""
        
        try:
            # Validate personality
            if personality not in self.personalities:
                raise ValidationError(f"Invalid personality: {personality}")
            
            # Check subscription limits
            current_bots = await self._get_user_active_bots(user.id, db)  # type: ignore
            if len(current_bots) >= subscription.max_bots:  # type: ignore
                raise BotInstanceError(
                    f"Maximum bot limit reached ({subscription.max_bots})"  # type: ignore
                )
            
            # Generate unique bot name
            if custom_name and custom_name.strip():
                bot_name = custom_name.strip()
            else:
                display = self.personalities[personality]["display_name"]
                bot_name = f"{display}_{int(datetime.utcnow().timestamp())}"
            
            mode = reply_mode if reply_mode in ["manual", "manualplus", "hybrid", "gpt"] else self.personalities[personality]["reply_mode"]
            
            # Create session file path
            session_file = self.session_storage_path / f"{bot_name}.session"
            
            # Create bot instance record
            bot_instance = BotInstance(
                user_id=user.id,  # type: ignore
                bot_name=bot_name,
                bot_username=f"@{bot_name.lower().replace(' ', '_')}",
                personality=personality,
                reply_mode=mode,
                phone_number=phone_number,
                session_file_path=str(session_file),
                session_status="offline",
                is_active=False,
                is_online=False,
                config=json.dumps({
                    "personality": self.personalities[personality],
                    "max_coins": subscription.max_coins,  # type: ignore
                    "features": subscription.get_features_list(),
                    "auto_reply": True,
                    "scheduler_enabled": "scheduler" in subscription.get_features_list(),
                    "created_at": datetime.utcnow().isoformat()
                }),
                triggers=json.dumps(self.personalities[personality]["default_triggers"])
            )
            
            if db:
                db.add(bot_instance)
                await db.commit()
                await db.refresh(bot_instance)
            
            logger.info(f"Bot instance created: {bot_name} for user {user.username}")
            return bot_instance
            
        except Exception as e:
            logger.error(f"Failed to create bot instance: {e}")
            raise BotInstanceError(f"Bot creation failed: {e}")
    
    async def _start_bot_process(self, bot_instance: BotInstance, db: Optional[AsyncSession]) -> None:
        """Start the actual bot process asynchronously and track it"""
        try:
            logger.info(f"Starting bot process: {bot_instance.bot_name} (ID: {bot_instance.id})")
            
            # Check if already running
            existing_proc = _running_processes.get(bot_instance.id)
            if existing_proc and existing_proc.poll() is None:
                logger.info(f"Bot {bot_instance.bot_name} is already running (PID: {existing_proc.pid})")
                if db:
                    bot_instance.session_status = "active"
                    bot_instance.is_active = True
                    bot_instance.is_online = True
                    await db.commit()
                return

            # Determine python executable
            venv_python = ROOT / ".venv" / "bin" / "python"
            python_bin = str(venv_python) if venv_python.exists() else sys.executable

            # Create bot configuration file
            config_file = await self._create_bot_config(bot_instance)

            # Determine launch command
            if bot_instance.personality == "baron" or "baron" in (bot_instance.bot_name or "").lower():
                baron_script = ROOT / "launchers" / "baron_bot_launcher.py"
                launch_command = [python_bin, str(baron_script), "start"]
            else:
                runner_script = ROOT / "scripts" / "development" / "run_single_bot.py"
                launch_command = [
                    python_bin,
                    str(runner_script),
                    "--bot-id", str(bot_instance.id),
                    "--name", str(bot_instance.bot_name),
                    "--personality", str(bot_instance.personality or "gawatbaba"),
                    "--mode", str(bot_instance.reply_mode or "hybrid"),
                    "--session", str(bot_instance.session_file_path or ""),
                    "--config", str(config_file),
                ]

            # Setup log file
            log_dir = ROOT / "logs"
            log_dir.mkdir(exist_ok=True)
            log_path = log_dir / f"bot_{bot_instance.id}_{bot_instance.personality}.log"
            log_fp = open(log_path, "a", encoding="utf-8")

            # Spawn process non-blocking
            proc = subprocess.Popen(
                launch_command,
                stdout=log_fp,
                stderr=subprocess.STDOUT,
                cwd=str(ROOT),
                start_new_session=True,
            )
            _running_processes[bot_instance.id] = proc

            # Update bot status in DB
            if db:
                bot_instance.session_status = "active"
                bot_instance.start_bot()
                bot_instance.is_active = True
                bot_instance.is_online = True
                bot_instance.last_error = None
                await db.commit()

            logger.info(f"Bot process started successfully: {bot_instance.bot_name} (PID: {proc.pid})")

            # Monitor process asynchronously in background without blocking this call
            asyncio.create_task(self._monitor_bot_process(bot_instance, proc, db))

        except Exception as e:
            logger.error(f"Failed to start bot process: {e}")
            if db:
                bot_instance.log_error(str(e))
                bot_instance.session_status = "error"
                bot_instance.is_active = False
                bot_instance.is_online = False
                await db.commit()
            raise BotInstanceError(f"Failed to start bot: {e}")
    
    async def _create_bot_config(self, bot_instance: BotInstance) -> Path:
        """Create configuration file for bot instance"""
        config_data = {
            "bot_name": bot_instance.bot_name,
            "personality": bot_instance.personality,
            "reply_mode": bot_instance.reply_mode,
            "session_file": bot_instance.session_file_path,
            "user_id": bot_instance.user_id,
            "triggers": json.loads(bot_instance.triggers or "[]"),  # type: ignore
            "config": json.loads(bot_instance.config or "{}"),  # type: ignore
            
            # API settings
            "api_base_url": "http://localhost:8000",
            "openai_api_key": settings.OPENAI_API_KEY,
            "openai_model": settings.OPENAI_MODEL,
            
            # Telegram settings
            "telegram_api_id": settings.TELEGRAM_API_ID,
            "telegram_api_hash": settings.TELEGRAM_API_HASH,
            
            # Logging
            "log_level": "INFO",
            "log_file": f"logs/{bot_instance.bot_name}.log"
        }
        
        config_file = self.session_storage_path / f"{bot_instance.bot_name}_config.json"
        config_file.write_text(json.dumps(config_data, indent=2))
        
        return config_file
    
    async def _monitor_bot_process(
        self, 
        bot_instance: BotInstance, 
        process: Any,
        db: Optional[AsyncSession]
    ) -> None:
        """Monitor bot process health without blocking request"""
        try:
            loop = asyncio.get_running_loop()
            await loop.run_in_executor(None, process.wait)
            exit_code = process.returncode
            if _running_processes.get(bot_instance.id) is process:
                _running_processes.pop(bot_instance.id, None)

            logger.info(f"Bot process exited: {bot_instance.bot_name} with code {exit_code}")
            if db:
                try:
                    if exit_code == 0:
                        bot_instance.session_status = "stopped"
                    else:
                        bot_instance.session_status = "error"
                        bot_instance.log_error(f"Process exited with code {exit_code}")
                    bot_instance.is_active = False
                    bot_instance.is_online = False
                    await db.commit()
                except Exception as dberr:
                    logger.warning(f"Could not update db on process exit: {dberr}")
        except Exception as e:
            logger.error(f"Error monitoring bot process: {e}")
    
    async def stop_bot_instance(self, bot_instance: BotInstance, db: AsyncSession) -> None:
        """Stop a running bot instance"""
        try:
            proc = _running_processes.get(bot_instance.id)
            if proc:
                try:
                    proc.terminate()
                    try:
                        proc.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                except Exception as e:
                    logger.warning(f"Error terminating process: {e}")
                _running_processes.pop(bot_instance.id, None)

            # If Baron, also check baron_live.sh stop or PID lock
            if bot_instance.personality == "baron" or "baron" in (bot_instance.bot_name or "").lower():
                baron_live_sh = ROOT / "launchers" / "baron_live.sh"
                if baron_live_sh.exists():
                    try:
                        subprocess.run(["/bin/sh", str(baron_live_sh), "stop"], cwd=str(ROOT), timeout=5)
                    except Exception:
                        pass

            # Update database
            bot_instance.stop_bot("User requested stop")
            bot_instance.session_status = "stopped"
            bot_instance.is_active = False
            bot_instance.is_online = False
            await db.commit()
            
            logger.info(f"Bot instance stopped: {bot_instance.bot_name}")
            
        except Exception as e:
            logger.error(f"Failed to stop bot instance: {e}")
            raise BotInstanceError(f"Failed to stop bot: {e}")
    
    async def restart_bot_instance(self, bot_instance: BotInstance, db: AsyncSession) -> None:
        """Restart a bot instance"""
        try:
            # Stop first
            await self.stop_bot_instance(bot_instance, db)
            
            # Wait a bit
            await asyncio.sleep(2)
            
            # Start again
            await self._start_bot_process(bot_instance, db)
            
            logger.info(f"Bot instance restarted: {bot_instance.bot_name}")
            
        except Exception as e:
            logger.error(f"Failed to restart bot instance: {e}")
            raise BotInstanceError(f"Failed to restart bot: {e}")
    
    async def get_bot_status(self, bot_instance: BotInstance) -> Dict[str, Any]:
        """Get comprehensive bot status with real process check"""
        proc = _running_processes.get(bot_instance.id)
        is_running = proc is not None and proc.poll() is None

        # Check Baron lock / pid if Baron personality
        if not is_running and (bot_instance.personality == "baron" or "baron" in (bot_instance.bot_name or "").lower()):
            lock_file = ROOT / "data" / "baron_live.lock"
            pid_file = Path("/tmp/gavatcore-baron-live.pid")
            target_file = lock_file if lock_file.exists() else pid_file
            if target_file.exists():
                try:
                    pid_text = target_file.read_text().strip()
                    if pid_text.isdigit():
                        pid = int(pid_text)
                        os.kill(pid, 0)
                        is_running = True
                except Exception:
                    pass

        actual_status = "active" if is_running else (bot_instance.session_status if bot_instance.session_status != "active" else "offline")

        return {
            "bot_name": bot_instance.bot_name,
            "personality": bot_instance.personality,
            "status": actual_status,
            "is_active": is_running,
            "is_online": is_running,
            "uptime_seconds": bot_instance.uptime_seconds if is_running else 0,
            "messages_sent": bot_instance.messages_sent or 0,
            "messages_received": bot_instance.messages_received or 0,
            "coins_used": bot_instance.coins_used or 0,
            "last_seen": bot_instance.last_seen_at.isoformat() if bot_instance.last_seen_at else None,
            "error_count": bot_instance.error_count or 0,
            "last_error": bot_instance.last_error,
        }
    
    async def _get_user_active_bots(self, user_id: int, db: Optional[AsyncSession]) -> List[BotInstance]:
        """Get user's active bot instances"""
        if not db:
            return []
            
        stmt = select(BotInstance).where(
            BotInstance.user_id == user_id,
            BotInstance.is_active == True  # type: ignore
        )
        result = await db.execute(stmt)
        return list(result.scalars().all())
    
    async def create_default_bot_for_subscription(
        self,
        user: User,
        subscription: Subscription,
        db: AsyncSession
    ) -> BotInstance:
        """Create default bot when subscription is activated"""
        
        # Determine default personality based on plan
        personality_map = {
            "trial": "yayincilara",
            "starter": "yayincilara", 
            "pro": "xxxgeisha",
            "deluxe": "gawatbaba"
        }
        
        default_personality = personality_map.get(
            subscription.plan_name,  # type: ignore
            "yayincilara"
        )
        
        logger.info(f"Creating default bot for user {user.username} with plan {subscription.plan_name}")  # type: ignore
        
        return await self.create_bot_instance(
            user=user,
            subscription=subscription,
            personality=default_personality,
            db=db
        )
