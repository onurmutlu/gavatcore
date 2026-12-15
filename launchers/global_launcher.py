#!/usr/bin/env python3
"""
🚀 GAVATCore Global Bot Launcher
================================
Consolidates all individual and multi-bot launchers into a single, unified,
production-ready CLI and programmatic orchestrator:

- babagavat_simple_launcher.py
- baron_bot_launcher.py & baron_simple_launcher.py
- catir_cutur_launcher.py & catir_cutur_bot_launcher.py
- gavatcore_2_0_launcher.py & gavatcore_2_1_launcher.py
- gavatcore_master_launcher.py & gavatcore_ultimate_launcher.py
- gawatbaba_launcher.py
- geisha_simple_launcher.py & xxxgeisha_launcher.py
- lara_bot_launcher.py & yayincilara_launcher.py
- launch_scalable_gavatcore.py
- multi_bot_launcher.py & simple_3bot_launcher.py
- ultimate_gavatcore_launcher.py

Commands:
    list             List all discovered bots, phone numbers, and session status
    status           Display system runtime health, locks, and active sessions
    start            Start one bot, multiple bots, or all bots
    login            Authenticate / Authorize a bot interactively or via flags
    cleanup          Remove stale SQLite session lock files and temporary journals
    test-gpt         Test AI/Character Engine response for a given bot

Usage Examples:
    python launchers/global_launcher.py list
    python launchers/global_launcher.py status
    python launchers/global_launcher.py start --bot baron
    python launchers/global_launcher.py start --bots baron,lara,geisha
    python launchers/global_launcher.py start --all
    python launchers/global_launcher.py start --bot lara --mode simple
    python launchers/global_launcher.py login --bot baron --code 12345
    python launchers/global_launcher.py cleanup
"""

from __future__ import annotations

import argparse
import asyncio
from dataclasses import dataclass, field
from datetime import datetime
import fcntl
import glob
import json
import logging
import os
from pathlib import Path
import random
import re
import signal
import sqlite3
import sys
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Set, Tuple

# Auto-bootstrap virtual environment if running directly with system python
ROOT_DIR = Path(__file__).resolve().parent.parent
VENV_PYTHON = ROOT_DIR / ".venv/bin/python"
if (
    VENV_PYTHON.exists()
    and Path(sys.executable).resolve() != VENV_PYTHON.resolve()
    and os.environ.get("GLOBAL_LAUNCHER_BOOTSTRAPPED") != "1"
):
    os.environ["GLOBAL_LAUNCHER_BOOTSTRAPPED"] = "1"
    os.execv(
        str(VENV_PYTHON),
        [str(VENV_PYTHON), str(Path(__file__).resolve()), *sys.argv[1:]],
    )

sys.path.insert(0, str(ROOT_DIR))
os.chdir(ROOT_DIR)

try:
    from dotenv import load_dotenv
    load_dotenv(ROOT_DIR / ".env")
except ImportError:
    pass

import logging
import structlog
from telethon import TelegramClient, events
from telethon.errors import (
    ChannelInvalidError,
    ChannelPrivateError,
    ChatAdminRequiredError,
    ChatWriteForbiddenError,
    FloodWaitError,
    PasswordHashInvalidError,
    PhoneCodeExpiredError,
    PhoneCodeInvalidError,
    PhoneNumberInvalidError,
    RPCError,
    SessionPasswordNeededError,
    UserBannedInChannelError,
)
from telethon.tl.functions.contacts import AddContactRequest
from telethon.tl.types import InputUser, MessageEntityMention, MessageEntityMentionName, User

# Suppress noisy Telethon internal background loggers (diff updates, mtproto sender info, timestamp warnings)
for _noisy_logger in (
    "telethon",
    "telethon.client.updates",
    "telethon.client.users",
    "telethon.network.mtprotosender",
    "telethon.network.connection",
):
    logging.getLogger(_noisy_logger).setLevel(logging.ERROR)

# Logging setup
logger = structlog.get_logger("gavatcore.global_launcher")

# Try to import API keys from config
try:
    from config import TELEGRAM_API_ID, TELEGRAM_API_HASH, OPENAI_API_KEY
except Exception:
    TELEGRAM_API_ID = int(os.getenv("TELEGRAM_API_ID", "0"))
    TELEGRAM_API_HASH = os.getenv("TELEGRAM_API_HASH", "")
    OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")

SESSIONS_DIR = ROOT_DIR / "sessions"
LOCKS_DIR = ROOT_DIR / "data/locks"
PERSONAS_DIR = ROOT_DIR / "data/personas"
PROFILES_DIR = ROOT_DIR / "data/profiles"

# Lead Agent integration for passive group monitoring
try:
    from services.lead_agent.outreach_agent import ShowgirlOutreachAgent
    lead_outreach_agent = ShowgirlOutreachAgent()
except Exception:
    lead_outreach_agent = None


# ==============================================================================
# 1. BOT DATA STRUCTURES & REGISTRY
# ==============================================================================

@dataclass
class BotInfo:
    """Represents discovered or configured bot metadata."""
    key: str
    display_name: str
    phone: str
    persona_file: Optional[Path]
    session_path: Path
    reply_mode: str = "ai"
    personality_prompt: str = ""
    aliases: List[str] = field(default_factory=list)
    raw_persona: Dict[str, Any] = field(default_factory=dict)

    @property
    def clean_phone(self) -> str:
        return self.phone.replace("+", "").replace(" ", "").replace("-", "")

    @property
    def session_exists(self) -> bool:
        return self.session_path.exists()

    @property
    def session_size_kb(self) -> float:
        if self.session_exists:
            return round(self.session_path.stat().st_size / 1024, 1)
        return 0.0

    @property
    def is_sqlite_valid(self) -> bool:
        if not self.session_exists:
            return False
        try:
            conn = sqlite3.connect(str(self.session_path), timeout=3.0)
            cursor = conn.cursor()
            cursor.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='sessions';"
            )
            has_table = bool(cursor.fetchone() is not None)
            conn.close()
            return bool(has_table)
        except Exception:
            return False


# Built-in presets to guarantee backward compatibility with existing launchers
BUILTIN_PRESETS: Dict[str, Dict[str, Any]] = {
    "baron": {
        "display_name": "Baron",
        "phone": "+905325566496",
        "persona_file": PERSONAS_DIR / "baron.json",
        "aliases": ["asil_baron", "baronbaba"],
    },
    "lara": {
        "display_name": "Yayıncı Lara",
        "phone": "+905382617727",
        "persona_file": PERSONAS_DIR / "yayincilara.json",
        "aliases": ["yayincilara", "yayinici_lara"],
    },
    "geisha": {
        "display_name": "Geisha - VIP Moderatör",
        "phone": "+905486306226",
        "persona_file": PERSONAS_DIR / "xxxgeisha.json",
        "aliases": ["xxxgeisha"],
    },
    "babagavat": {
        "display_name": "GawatBaba (@babagawat)",
        "phone": "+905341270212",
        "persona_file": PERSONAS_DIR / "babagavat.json",
        "aliases": ["baba_gavat", "gawatbaba", "gawat_baba"],
    },
    "yagmur": {
        "display_name": "Yağmur",
        "phone": "+447832134241",
        "persona_file": PERSONAS_DIR / "yagmur.json",
        "aliases": ["yagmurpriv"],
    },
    "zehra": {
        "display_name": "Zehra",
        "phone": "+905318182218",
        "persona_file": PERSONAS_DIR / "zehra.json",
        "aliases": [],
    },
}


class BotRegistry:
    """Discovers and resolves bots dynamically from filesystem and presets."""

    def __init__(self, personas_dir: Path = PERSONAS_DIR, sessions_dir: Path = SESSIONS_DIR) -> None:
        self.personas_dir = personas_dir
        self.sessions_dir = sessions_dir
        self._bots: Dict[str, BotInfo] = {}
        self._alias_map: Dict[str, str] = {}
        self.reload()

    def reload(self) -> None:
        """Scan directories and load all bots."""
        self._bots.clear()
        self._alias_map.clear()

        # 1. Load built-in presets first
        for key, preset in BUILTIN_PRESETS.items():
            self._register_preset(key, preset)

        # 2. Dynamically scan personas directory
        if self.personas_dir.exists():
            for p_file in self.personas_dir.glob("*.json"):
                if p_file.stem.endswith(".banned"):
                    continue
                self._load_persona_file(p_file)

        # 3. Dynamically scan profiles directory
        if PROFILES_DIR.exists():
            for p_file in PROFILES_DIR.glob("*.json"):
                self._load_persona_file(p_file)

    def _resolve_session_path(self, key: str, phone: str, aliases: Sequence[str]) -> Path:
        """Find matching .session file in sessions directory or determine target path."""
        clean_phone = phone.replace("+", "").replace(" ", "").replace("-", "")
        candidates = [
            f"_{clean_phone}.session",
            f"{clean_phone}.session",
            f"{key}.session",
            f"{key}_conversation.session",
        ]
        for alias in aliases:
            candidates.extend([f"{alias}.session", f"{alias}_conversation.session"])

        for cand in candidates:
            cand_path = self.sessions_dir / cand
            if cand_path.exists():
                return cand_path

        # Default fallback target
        return self.sessions_dir / f"_{clean_phone}.session"

    def _register_preset(self, key: str, preset: Dict[str, Any]) -> None:
        persona_path: Path = preset.get("persona_file") or (self.personas_dir / f"{key}.json")
        raw_persona: Dict[str, Any] = {}
        prompt = ""
        reply_mode = "ai"
        phone = preset.get("phone", "")

        if persona_path.exists():
            try:
                with open(persona_path, "r", encoding="utf-8") as f:
                    raw_persona = json.load(f)
                    phone = raw_persona.get("phone") or phone
                    reply_mode = raw_persona.get("reply_mode", "ai")
                    p_obj = raw_persona.get("persona") or {}
                    if isinstance(p_obj, dict):
                        prompt = p_obj.get("gpt_prompt", "")
            except Exception as e:
                logger.warning(f"Persona JSON yüklenemedi: {persona_path}: {e}")

        aliases = preset.get("aliases", [])
        session_path = self._resolve_session_path(key, phone, aliases)

        info = BotInfo(
            key=key,
            display_name=preset.get("display_name", key.capitalize()),
            phone=phone,
            persona_file=persona_path if persona_path.exists() else None,
            session_path=session_path,
            reply_mode=reply_mode,
            personality_prompt=prompt,
            aliases=aliases,
            raw_persona=raw_persona,
        )
        self._bots[key] = info
        self._alias_map[key.lower()] = key
        for alias in aliases:
            self._alias_map[alias.lower()] = key

    def _load_persona_file(self, file_path: Path) -> None:
        key = file_path.stem.lower()
        if key in self._alias_map:
            # Already mapped to a primary key; update metadata if missing
            primary_key = self._alias_map[key]
            bot = self._bots[primary_key]
            if not bot.persona_file or not bot.persona_file.exists():
                bot.persona_file = file_path
            return

        try:
            with open(file_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            return

        phone = data.get("phone") or ""
        display_name = data.get("display_name") or data.get("name") or key.capitalize()
        reply_mode = data.get("reply_mode", "ai")
        p_obj = data.get("persona") or {}
        prompt = p_obj.get("gpt_prompt", "") if isinstance(p_obj, dict) else ""

        session_path = self._resolve_session_path(key, phone, [])

        info = BotInfo(
            key=key,
            display_name=display_name,
            phone=phone,
            persona_file=file_path,
            session_path=session_path,
            reply_mode=reply_mode,
            personality_prompt=prompt,
            aliases=[],
            raw_persona=data,
        )
        self._bots[key] = info
        self._alias_map[key] = key

    def get(self, name_or_alias: str) -> Optional[BotInfo]:
        """Lookup bot by canonical key or alias (case-insensitive)."""
        target = name_or_alias.strip().lower()
        primary_key = self._alias_map.get(target)
        if primary_key:
            return self._bots.get(primary_key)
        # Try finding by clean phone number
        clean_target = target.replace("+", "")
        for bot in self._bots.values():
            if bot.clean_phone and bot.clean_phone == clean_target:
                return bot
        return None

    def list_all(self) -> List[BotInfo]:
        """Return all registered bots sorted by name."""
        return sorted(self._bots.values(), key=lambda b: b.key)

    def list_active(self) -> List[BotInfo]:
        """Return bots that have valid, existing session files, deduplicated by session path."""
        seen_sessions: set[str] = set()
        active: List[BotInfo] = []
        for b in self.list_all():
            if b.session_exists and b.is_sqlite_valid:
                canon_path = str(b.session_path.resolve())
                if canon_path not in seen_sessions:
                    seen_sessions.add(canon_path)
                    active.append(b)
        return active


# ==============================================================================
# 2. LOCK & SESSION CLEANUP UTILITIES
# ==============================================================================

class LockManager:
    """Manages process file locks per bot to prevent concurrent execution conflicts."""

    def __init__(self, locks_dir: Path = LOCKS_DIR) -> None:
        self.locks_dir = locks_dir
        self.locks_dir.mkdir(parents=True, exist_ok=True)
        self._active_handles: Dict[str, Any] = {}

    def get_running_pid(self, bot_key: str) -> Optional[int]:
        """Check if bot_key is currently locked or running, returning PID if found."""
        candidate_locks = [
            self.locks_dir / f"{bot_key}.lock",
            ROOT_DIR / "data" / f"{bot_key}_live.lock",
        ]
        for lock_file in candidate_locks:
            if not lock_file.exists():
                continue
            try:
                handle = open(lock_file, "r+")
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                handle.close()
            except (BlockingIOError, OSError):
                try:
                    content = lock_file.read_text().strip()
                    for line in content.splitlines():
                        if line.startswith("pid="):
                            return int(line.split("=")[1])
                        if line.isdigit():
                            return int(line)
                except Exception:
                    pass
                return -1

        try:
            import psutil
            current_pid = os.getpid()
            for proc in psutil.process_iter(['pid', 'cmdline']):
                if proc.info['pid'] == current_pid:
                    continue
                cmdline = proc.info.get('cmdline') or []
                cmd_str = " ".join(cmdline)
                if (f"{bot_key}_bot_launcher.py" in cmd_str and "start" in cmd_str) or \
                   ("global_launcher.py" in cmd_str and (f"--bot {bot_key}" in cmd_str or f"-b {bot_key}" in cmd_str)):
                    return proc.info['pid']
        except Exception:
            pass
        return None

    def acquire(self, bot_key: str) -> bool:
        """Acquire non-blocking exclusive lock for bot_key."""
        running_pid = self.get_running_pid(bot_key)
        if running_pid is not None:
            return False
        lock_file = self.locks_dir / f"{bot_key}.lock"
        handle = open(lock_file, "a+")
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            handle.seek(0)
            handle.truncate()
            handle.write(f"pid={os.getpid()}\ntime={datetime.now().isoformat()}\n")
            handle.flush()
            self._active_handles[bot_key] = handle
            return True
        except (BlockingIOError, OSError):
            handle.close()
            return False

    def release(self, bot_key: str) -> None:
        """Release lock for bot_key."""
        handle = self._active_handles.pop(bot_key, None)
        if handle:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                handle.close()
            except Exception:
                pass
            lock_file = self.locks_dir / f"{bot_key}.lock"
            if lock_file.exists():
                try:
                    lock_file.unlink()
                except Exception:
                    pass

    def release_all(self) -> None:
        """Release all held locks."""
        keys = list(self._active_handles.keys())
        for k in keys:
            self.release(k)

    def is_locked(self, bot_key: str) -> bool:
        """Check if bot_key is currently locked by a live process."""
        return self.get_running_pid(bot_key) is not None


def cleanup_stale_locks(sessions_dir: Path = SESSIONS_DIR, locks_dir: Path = LOCKS_DIR) -> Dict[str, int]:
    """Clean up orphan SQLite session temporary files and stale lockfiles."""
    result = {"session_journals": 0, "stale_locks": 0}

    # Clean session journal / wal / shm files
    for pattern in ("*.session-journal", "*.session-wal", "*.session-shm"):
        for path_str in glob.glob(str(sessions_dir / pattern)):
            try:
                os.remove(path_str)
                result["session_journals"] += 1
            except OSError:
                pass

    # Clean stale locks
    if locks_dir.exists():
        for lock_file in locks_dir.glob("*.lock"):
            try:
                handle = open(lock_file, "r+")
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
                handle.close()
                lock_file.unlink()
                result["stale_locks"] += 1
            except (BlockingIOError, OSError):
                # Currently held by an active process, keep it
                pass

    return result


# ==============================================================================
# 3. BOT RUNNER & EVENT HANDLER
# ==============================================================================

class BotRunner:
    """Manages the lifecycle, client connection, and messaging for a single bot."""

    def __init__(
        self,
        bot_info: BotInfo,
        mode: str = "ai",
        dry_run: bool = False,
        api_id: int = TELEGRAM_API_ID,
        api_hash: str = TELEGRAM_API_HASH,
        aggressive: bool = False,
        broadcast_interval: int = 180,
        spam_aware: bool = False,
        campaign: bool = False,
        campaign_type: str = "stars",
        no_dm: bool = False,
    ) -> None:
        self.bot_info = bot_info
        self.mode = mode.lower()  # "ai", "simple", "dm-only", "aggressive", "spam-aware"
        self.dry_run = dry_run
        self.api_id = api_id
        self.api_hash = api_hash
        self.is_spam_aware = (self.mode in ("spam-aware", "spam_aware")) or spam_aware
        self.is_aggressive = ((self.mode == "aggressive") or aggressive) and not self.is_spam_aware
        self.broadcast_interval = max(30, broadcast_interval)
        self.no_dm = no_dm

        # Campaign broadcast auto-detection
        self.campaign_requested = campaign
        self.campaign_type = campaign_type
        camp_path = ROOT_DIR / f"config/{self.bot_info.key}_campaign.json"
        if not camp_path.exists() and self.bot_info.key == "baron":
            camp_path = ROOT_DIR / "config/baron_campaign.json"
        is_json_campaign_enabled = False
        if camp_path and camp_path.exists():
            try:
                c_data = json.loads(camp_path.read_text(encoding="utf-8"))
                is_json_campaign_enabled = bool(c_data.get("broadcast", {}).get("enabled", False))
            except Exception:
                pass
        self.campaign_active = (self.campaign_requested or is_json_campaign_enabled or self.is_aggressive) and not self.is_spam_aware

        self.client: Optional[TelegramClient] = None
        self.is_running = False
        self.me_user: Optional[User] = None
        self.started_at: Optional[datetime] = None
        self.promo_task: Optional[asyncio.Task] = None
        self.admin_outreach_task: Optional[asyncio.Task] = None
        self.admin_outreach_queue: asyncio.Queue = asyncio.Queue()
        self.daily_dm_count: int = 0
        self.max_daily_dms: int = 25
        self._group_last_replied: Dict[int, float] = {}
        self._user_last_replied: Dict[int, float] = {}
        self.aggressive_cooldown = 30.0  # seconds between aggressive replies per group
        self.stats = {
            "messages_received": 0,
            "dms_handled": 0,
            "group_messages_handled": 0,
            "promo_broadcasts_sent": 0,
            "aggressive_engagements": 0,
            "contacts_added": 0,
            "errors": 0,
        }
        from core.tenant_models import TenantDatabase
        self.db = TenantDatabase(str(ROOT_DIR / "gavatcore_v2.db"))
        self.our_member_ids: Set[int] = self._get_our_member_ids()
        self._recent_logged_outgoing: Dict[str, float] = {}

        # Hybrid Mode: operator takeover & conversation cut-off
        self.paused_chats: Dict[int, float] = {}
        self._pending_tasks: Dict[int, asyncio.Task] = {}
        self._bot_sent_message_ids: Set[int] = set()
        from collections import deque
        self._bot_sent_texts: deque[str] = deque(maxlen=200)
        self._init_hybrid_db()

    def _get_our_member_ids(self) -> Set[int]:
        """Fetch IDs of authorized users, admins, and all registered bots/accounts in our network."""
        member_ids: Set[int] = set()
        if self.me_user and getattr(self.me_user, "id", None):
            member_ids.add(int(self.me_user.id))

        # 1. Config & Environment authorized users
        try:
            from config import AUTHORIZED_USERS
            if isinstance(AUTHORIZED_USERS, (list, set, tuple)):
                for uid in AUTHORIZED_USERS:
                    if uid:
                        member_ids.add(int(uid))
        except Exception:
            pass

        for env_var in ("AUTHORIZED_USERS", "ADMIN_IDS"):
            val = os.getenv(env_var, "")
            if val:
                for part in val.split(","):
                    part = part.strip()
                    if part.isdigit():
                        member_ids.add(int(part))

        # 2. Database tenant bots, accounts, and members
        db_path = ROOT_DIR / "gavatcore_v2.db"
        if db_path.exists():
            try:
                with sqlite3.connect(str(db_path)) as conn:
                    cur = conn.cursor()
                    try:
                        for r in cur.execute("SELECT telegram_user_id FROM tenant_bots WHERE telegram_user_id IS NOT NULL"):
                            if r[0]:
                                member_ids.add(int(r[0]))
                    except Exception:
                        pass
                    try:
                        for r in cur.execute("SELECT telegram_id FROM tenant_members WHERE telegram_id IS NOT NULL"):
                            if r[0]:
                                member_ids.add(int(r[0]))
                    except Exception:
                        pass
                    try:
                        for r in cur.execute("SELECT owner_telegram_id FROM tenant_accounts WHERE owner_telegram_id IS NOT NULL"):
                            if r[0]:
                                member_ids.add(int(r[0]))
                    except Exception:
                        pass
            except Exception as e:
                logger.debug(f"Failed to load our_member_ids from DB: {e}")

        return member_ids

    async def connect_and_validate(self) -> Tuple[bool, str]:
        """Connect Telegram client and verify authorization status."""
        if not self.api_id or not self.api_hash:
            return False, "TELEGRAM_API_ID veya TELEGRAM_API_HASH eksik (.env kontrol edin)."

        session_stem = str(self.bot_info.session_path)
        if session_stem.endswith(".session"):
            session_stem = session_stem[:-8]

        self.client = TelegramClient(
            session_stem,
            self.api_id,
            self.api_hash,
            device_model=f"{self.bot_info.display_name} Bot",
            system_version="GAVATCore Global v3.0",
            app_version="GavatCore/GlobalLauncher",
        )

        try:
            await self.client.connect()
        except Exception as e:
            err_msg = str(e)
            if "database is locked" in err_msg.lower():
                running_pid = LockManager().get_running_pid(self.bot_info.key)
                pid_info = f" (PID {running_pid})" if running_pid and running_pid > 0 else ""
                return False, (
                    f"Session veritabanı kilitli ({e}){pid_info}. "
                    f"Bu bot ({self.bot_info.key}) şu anda başka bir süreçte zaten çalışıyor! "
                    f"Yeni bir süreç başlatmadan önce diğer süreci durdurun ('python launchers/global_launcher.py stop --bot {self.bot_info.key}')."
                )
            return False, f"Telegram sunucusuna bağlanılamadı: {e}"

        is_auth = await self.client.is_user_authorized()
        if not is_auth:
            return False, "Session dosyası mevcut değil veya oturum açılmamış. 'login' komutunu kullanın."

        self.me_user = await self.client.get_me()
        if self.me_user and getattr(self.me_user, "id", None):
            self.our_member_ids.add(int(self.me_user.id))
        self._wrap_client_send_message()
        return True, "Oturum doğrulandı."

    def _init_hybrid_db(self) -> None:
        """Initialize hybrid mode persistence table in SQLite database and load paused chats."""
        db_path = ROOT_DIR / "gavatcore_v2.db"
        try:
            with sqlite3.connect(str(db_path)) as conn:
                conn.execute(
                    """CREATE TABLE IF NOT EXISTS hybrid_chat_states (
                        bot_key TEXT NOT NULL,
                        chat_id INTEGER NOT NULL,
                        status TEXT NOT NULL,
                        paused_at REAL,
                        updated_at TEXT,
                        PRIMARY KEY (bot_key, chat_id)
                    )"""
                )
                cur = conn.cursor()
                for row in cur.execute(
                    "SELECT chat_id FROM hybrid_chat_states WHERE bot_key = ? AND status = 'paused'",
                    (self.bot_info.key,)
                ):
                    self.paused_chats[int(row[0])] = time.time()
                if self.paused_chats:
                    logger.info(f"[{self.bot_info.key}] Hibrit mod: {len(self.paused_chats)} durdurulmuş sohbet yüklendi.")
        except Exception as e:
            logger.debug(f"Hybrid DB init error: {e}")

    def pause_chat(self, chat_id: int) -> None:
        """Pause AI auto-replies for this chat (operator takeover)."""
        self.paused_chats[chat_id] = time.time()
        db_path = ROOT_DIR / "gavatcore_v2.db"
        try:
            with sqlite3.connect(str(db_path)) as conn:
                conn.execute(
                    """INSERT INTO hybrid_chat_states (bot_key, chat_id, status, paused_at, updated_at)
                       VALUES (?, ?, 'paused', ?, datetime('now'))
                       ON CONFLICT(bot_key, chat_id) DO UPDATE SET
                           status = 'paused',
                           paused_at = excluded.paused_at,
                           updated_at = excluded.updated_at""",
                    (self.bot_info.key, int(chat_id), time.time())
                )
        except Exception as e:
            logger.debug(f"Save hybrid pause state error: {e}")

    def unpause_chat(self, chat_id: int) -> None:
        """Resume AI auto-replies for this chat."""
        self.paused_chats.pop(chat_id, None)
        db_path = ROOT_DIR / "gavatcore_v2.db"
        try:
            with sqlite3.connect(str(db_path)) as conn:
                conn.execute(
                    """INSERT INTO hybrid_chat_states (bot_key, chat_id, status, paused_at, updated_at)
                       VALUES (?, ?, 'active', NULL, datetime('now'))
                       ON CONFLICT(bot_key, chat_id) DO UPDATE SET
                           status = 'active',
                           paused_at = NULL,
                           updated_at = excluded.updated_at""",
                    (self.bot_info.key, int(chat_id))
                )
        except Exception as e:
            logger.debug(f"Save hybrid unpause state error: {e}")

    def is_chat_paused(self, chat_id: int) -> bool:
        """Check if chat is currently paused by hybrid mode operator takeover."""
        return chat_id in self.paused_chats

    def _cancel_pending_for_chat(self, chat_id: int) -> None:
        """Cancel any ongoing AI reply or debounce task for this chat."""
        task = self._pending_tasks.pop(chat_id, None)
        if task and not task.done():
            task.cancel()
        try:
            from services.telegram.unified_bot_handler import unified_bot_handler
            unified_bot_handler.cancel_user(self.bot_info.key, chat_id)
        except Exception:
            pass

    def _wrap_client_send_message(self) -> None:
        """Wrap client.send_message to track all outgoing messages sent by the bot code."""
        if not self.client:
            return
        orig_send_message = self.client.send_message
        runner_self = self

        async def tracked_send_message(*args: Any, **kwargs: Any) -> Any:
            text_val = ""
            if len(args) >= 2 and isinstance(args[1], str):
                text_val = args[1]
            elif "message" in kwargs and isinstance(kwargs["message"], str):
                text_val = kwargs["message"]

            if text_val:
                runner_self._bot_sent_texts.append(text_val.strip())

            result = await orig_send_message(*args, **kwargs)

            if result:
                if isinstance(result, list):
                    for m in result:
                        mid = getattr(m, "id", None)
                        if mid is not None:
                            runner_self._bot_sent_message_ids.add(int(mid))
                else:
                    mid = getattr(result, "id", None)
                    if mid is not None:
                        runner_self._bot_sent_message_ids.add(int(mid))
            return result

        self.client.send_message = tracked_send_message

    def setup_handlers(self) -> None:
        """Register Telethon event handlers according to selected mode."""
        if not self.client:
            return

        @self.client.on(events.NewMessage(incoming=True))
        async def incoming_message_handler(event: Any) -> None:
            self.stats["messages_received"] += 1
            try:
                # Don't respond to self
                if self.me_user and event.sender_id == self.me_user.id:
                    return

                # Safe get_sender: ignores inaccessible private channels or banned groups
                try:
                    sender = await event.get_sender()
                except (ChannelPrivateError, ChannelInvalidError, ChatAdminRequiredError, UserBannedInChannelError):
                    return
                except Exception as get_sender_err:
                    logger.debug("Sender could not be resolved", error=str(get_sender_err))
                    return

                if not sender or getattr(sender, "bot", False):
                    return

                sender_name = getattr(sender, "first_name", "") or getattr(sender, "title", "Kullanıcı")
                username = getattr(sender, "username", None)
                user_tag = f"@{username}" if username else f"ID:{getattr(sender, 'id', '?')}"
                text = (event.raw_text or "").strip()
                sender_id = getattr(sender, "id", None)
                is_our_member = bool(sender_id and (sender_id in self.our_member_ids))

                # Yetkili / Sahip uzaktan /ai_on veya /ai_off yazdıysa kontrol et
                clean_cmd = text.strip().casefold()
                if is_our_member and clean_cmd in ("/ai_on", "/ai_ac", ".ai_on", ".ai_ac", "/ai on", "/ai_baslat"):
                    self.unpause_chat(event.chat_id)
                    print(f"\n🟢 [{self.bot_info.display_name}] [HİBRİT MOD] Yetkili /ai_on komutu verdi. Chat {event.chat_id} için AI aktif edildi.\n")
                    try:
                        await event.reply("✅ [Hibrit Mod] Bu sohbette AI otomatik yanıtı tekrar aktifleştirildi.")
                    except Exception:
                        pass
                    return

                if is_our_member and clean_cmd in ("/ai_off", "/ai_kapat", ".ai_off", ".ai_kapat", "/ai off", "/ai_dur"):
                    self.pause_chat(event.chat_id)
                    self._cancel_pending_for_chat(event.chat_id)
                    print(f"\n🔴 [{self.bot_info.display_name}] [HİBRİT MOD] Yetkili /ai_off komutu verdi. Chat {event.chat_id} için AI durduruldu.\n")
                    try:
                        await event.reply("⏸️ [Hibrit Mod] Bu sohbette AI otomatik yanıtı durduruldu.")
                    except Exception:
                        pass
                    return

                # HİBRİT MOD KONTROLÜ: Operatör bu sohbeti devraldıysa bot tamamen sessiz kalır!
                if self.is_chat_paused(event.chat_id):
                    if event.is_private:
                        print(f"⏸️ [{self.bot_info.display_name}] [HİBRİT MOD - OPERATÖR DEVRALDI] Gelen DM: {sender_name} ({user_tag}): \"{text[:65]}\" -> Bot sessiz kalıyor.")
                    else:
                        addressed, reason = await self._is_addressed_to_bot(event, text)
                        if addressed:
                            chat_title = getattr(getattr(event, "chat", None), "title", "Grup")
                            print(f"⏸️ [{self.bot_info.display_name}] [HİBRİT MOD - OPERATÖR DEVRALDI] Grupta bota hitap edildi ({chat_title}): {sender_name} -> Bot sessiz kalıyor.")
                    return

                if self.dry_run:
                    print(f"🧪 [{self.bot_info.display_name}] [DRY-RUN] {sender_name} ({user_tag}): {text[:60]}")
                    return

                # Mode 1: SIMPLE (Echo / Logger only)
                if self.mode == "simple":
                    if event.is_private:
                        print(f"💬 [{self.bot_info.display_name}] [DM] {sender_name} ({user_tag}): \"{text[:65]}\"")
                    else:
                        addressed, reason = await self._is_addressed_to_bot(event, text)
                        chat_title = getattr(getattr(event, "chat", None), "title", "Grup")
                        if is_our_member:
                            print(f"👑 [{self.bot_info.display_name}] [Ekip/Üyemiz: {chat_title}] {sender_name} ({user_tag}): \"{text[:65]}\"")
                        elif addressed:
                            print(f"🎯 [{self.bot_info.display_name}] [Bota Hitap ({reason}): {chat_title}] {sender_name} ({user_tag}): \"{text[:65]}\"")
                    return

                # Mode 2: DM-ONLY or AI / HYBRID / AGGRESSIVE / SPAM-AWARE
                if event.is_private:
                    if self.no_dm:
                        print(f"📩 [{self.bot_info.display_name}] [Gelen DM - MANUEL MOD] {sender_name} ({user_tag}): \"{text[:65]}\" -> Otomatik yanıt kapalı.")
                        return
                    self.stats["dms_handled"] += 1
                    print(f"📩 [{self.bot_info.display_name}] [Gelen DM] {sender_name} ({user_tag}): \"{text[:65]}\"")
                    task = asyncio.create_task(self._handle_dm(event, sender, text))
                    self._pending_tasks[event.chat_id] = task
                    try:
                        await task
                    except asyncio.CancelledError:
                        print(f"🛑 [{self.bot_info.display_name}] [HİBRİT MOD] Bekleyen DM yanıtı iptal edildi (Operatör devraldı).")
                    finally:
                        if self._pending_tasks.get(event.chat_id) is task:
                            self._pending_tasks.pop(event.chat_id, None)

                elif self.mode != "dm-only":
                    self.stats["group_messages_handled"] += 1
                    chat_title = getattr(getattr(event, "chat", None), "title", "Grup")
                    addressed, reason = await self._is_addressed_to_bot(event, text)

                    # Otomatik Şovcu / Model Lead Tespiti (Grup mesajlarını analiz et)
                    if lead_outreach_agent and not is_our_member and text:
                        try:
                            has_media = bool(getattr(event, "media", None))
                            detected_lead = lead_outreach_agent.process_incoming_group_message(
                                text=text,
                                user_id=sender_id,
                                username=username,
                                first_name=sender_name,
                                group_id=getattr(event, "chat_id", None),
                                group_title=chat_title,
                                has_media=has_media,
                            )
                            if detected_lead:
                                print(f"💃 [{self.bot_info.display_name}] [ŞOVCU LEAD TESPİT EDİLDİ] #{detected_lead['id']} {user_tag} ({chat_title}): %{detected_lead['confidence_score']} Güven - {detected_lead['detected_category']}")
                        except Exception as lead_err:
                            logger.debug("Lead detection error", error=str(lead_err))

                    if is_our_member:
                        print(f"👑 [{self.bot_info.display_name}] [Ekip/Üyemiz: {chat_title}] {sender_name} ({user_tag}): \"{text[:65]}\"")
                    elif addressed:
                        print(f"🎯 [{self.bot_info.display_name}] [Bota Hitap ({reason}): {chat_title}] {sender_name} ({user_tag}): \"{text[:65]}\"")

                    task = asyncio.create_task(self._handle_group(event, sender, text, addressed_info=(addressed, reason)))
                    self._pending_tasks[event.chat_id] = task
                    try:
                        await task
                    except asyncio.CancelledError:
                        print(f"🛑 [{self.bot_info.display_name}] [HİBRİT MOD] Bekleyen grup yanıtı iptal edildi (Operatör devraldı).")
                    finally:
                        if self._pending_tasks.get(event.chat_id) is task:
                            self._pending_tasks.pop(event.chat_id, None)

            except (ChannelPrivateError, ChannelInvalidError, ChatAdminRequiredError, UserBannedInChannelError):
                # Private/forbidden channel updates are safely ignored without polluting terminal
                pass
            except FloodWaitError as fwe:
                logger.warning(f"[{self.bot_info.key}] FloodWait algılandı", seconds=fwe.seconds)
                print(f"⏳ [{self.bot_info.display_name}] Telegram FloodWait: {fwe.seconds} saniye bekleniyor...")
                await asyncio.sleep(fwe.seconds)
            except RPCError as rpc_err:
                self.stats["errors"] += 1
                logger.warning(f"[{self.bot_info.key}] Telegram RPC Hatası: {rpc_err}")
                print(f"⚠️ [{self.bot_info.display_name}] Telegram RPC Uyarısı: {rpc_err}")
            except Exception as exc:
                self.stats["errors"] += 1
                logger.error(f"[{self.bot_info.key}] Handler hatası", error=str(exc))
                print(f"❌ [{self.bot_info.display_name}] İşlem hatası: {exc}")

        @self.client.on(events.NewMessage(outgoing=True))
        async def outgoing_message_handler(event: Any) -> None:
            try:
                chat_id = int(event.chat_id)
                msg_id = getattr(event, "id", None)
                text = (event.raw_text or "").strip()
                if not text:
                    return

                # 1. Botun kendi kodunun gönderdiği mesajları tespit et ve yoksay
                if msg_id is not None and msg_id in self._bot_sent_message_ids:
                    self._bot_sent_message_ids.discard(msg_id)
                    return

                if text in self._bot_sent_texts:
                    try:
                        self._bot_sent_texts.remove(text)
                    except ValueError:
                        pass
                    if msg_id is not None:
                        self._bot_sent_message_ids.add(msg_id)
                    return

                now = time.time()
                if text in self._recent_logged_outgoing and (now - self._recent_logged_outgoing[text] < 30.0):
                    pass
                else:
                    self._recent_logged_outgoing[text] = now
                    if len(self._recent_logged_outgoing) > 120:
                        cutoff = now - 60.0
                        self._recent_logged_outgoing = {k: v for k, v in self._recent_logged_outgoing.items() if v > cutoff}

                # 2. Operatör komutları kontrolü (/ai_on, /ai_off, vb.)
                cmd = text.strip().casefold()
                if cmd in ("/ai_on", "/ai_ac", ".ai_on", ".ai_ac", "/ai on", "/ai baslat", "/ai_baslat"):
                    self.unpause_chat(chat_id)
                    print(f"\n🟢 [{self.bot_info.display_name}] [HİBRİT MOD] Operatör '{text}' yazdı: Bu sohbette AI tekrar AKTİF edildi! (Chat ID: {chat_id})\n")
                    return

                if cmd in ("/ai_off", "/ai_kapat", ".ai_off", ".ai_kapat", "/ai off", "/ai dur", "/ai_dur"):
                    self.pause_chat(chat_id)
                    self._cancel_pending_for_chat(chat_id)
                    print(f"\n🔴 [{self.bot_info.display_name}] [HİBRİT MOD] Operatör '{text}' yazdı: Bu sohbette AI DURDURULDU. (Chat ID: {chat_id})\n")
                    return

                # 3. Operatör kendisi yazdı -> HİBRİT MOD DEVREDE: Yazışmayı derhal kes!
                self.pause_chat(chat_id)
                self._cancel_pending_for_chat(chat_id)

                if event.is_private:
                    try:
                        dest = await event.get_chat()
                        dest_name = getattr(dest, "first_name", "") or getattr(dest, "title", "Kullanıcı")
                        username = getattr(dest, "username", None)
                        tag = f"@{username}" if username else f"ID:{getattr(dest, 'id', '?')}"
                        target_str = f"{dest_name} ({tag})"
                    except Exception:
                        target_str = "Kullanıcı"
                    if not self.no_dm:
                        print(f"\n🛑 [{self.bot_info.display_name}] [HİBRİT MOD - OPERATÖR YAZDI] DM -> {target_str}: \"{text[:65]}\"")
                        print(f"   ↳ ⚠️ Bot bu sohbette AI yazışmasını KESTİ (Chat ID: {chat_id}). Tekrar devretmek için: /ai_on\n")
                else:
                    chat_title = getattr(getattr(event, "chat", None), "title", "Grup")
                    print(f"\n🛑 [{self.bot_info.display_name}] [HİBRİT MOD - OPERATÖR YAZDI] Grup: {chat_title}: \"{text[:65]}\"")
                    print(f"   ↳ ⚠️ Bot bu grupta AI yazışmasını KESTİ (Chat ID: {chat_id}). Tekrar devretmek için: /ai_on\n")

            except Exception as e:
                logger.debug(f"Outgoing hybrid message handler error: {e}")

    async def _handle_dm(self, event: Any, sender: Any, text: str) -> None:
        """Dispatch DM handling via UnifiedBotHandler (Baron, Lara, Balkız, and all character bots)."""
        try:
            from services.telegram.unified_bot_handler import unified_bot_handler
            handled = await unified_bot_handler.handle_dm(
                client=self.client,
                sender=sender,
                message_text=text,
                message_id=event.id,
                bot_key=self.bot_info.key,
            )
            if handled:
                return
        except Exception as exc:
            logger.debug(f"[{self.bot_info.key}] UnifiedBotHandler DM fallback: {exc}")

        # Fallback to direct AI if unified handler didn't handle
        await self._respond_with_ai(event, sender, text, is_group=False)

    async def _is_addressed_to_bot(self, event: Any, text: str) -> tuple[bool, str]:
        """Check if group message addresses the bot via username, alias, trigger word, or reply."""
        text_lower = text.lower()
        my_username = (getattr(self.me_user, "username", "") or "").lower()
        my_id = getattr(self.me_user, "id", None)

        # 1. Mention check: @username, @key, @aliases
        candidate_handles = [self.bot_info.key.lower()]
        if my_username:
            candidate_handles.append(my_username)
        for al in self.bot_info.aliases:
            candidate_handles.append(al.lower())

        for handle in candidate_handles:
            if f"@{handle}" in text_lower:
                return True, f"@{handle} bahsetmesi"

        # 2. Telegram Mention entities check (UI click/tag)
        entities = getattr(getattr(event, "message", None), "entities", None) or getattr(event, "entities", None)
        if entities:
            for ent in entities:
                if isinstance(ent, MessageEntityMentionName) and my_id and ent.user_id == my_id:
                    return True, "Kullanıcı etiketi"
                elif isinstance(ent, MessageEntityMention):
                    offset = ent.offset
                    length = ent.length
                    mention_text = text[offset : offset + length].lower().lstrip("@")
                    if mention_text in candidate_handles:
                        return True, f"@{mention_text} bahsetmesi"

        # 3. Direct Reply check
        if getattr(event, "is_reply", False) or getattr(event, "reply_to_msg_id", None):
            try:
                reply_msg = await event.get_reply_message()
                if reply_msg and my_id and reply_msg.sender_id == my_id:
                    return True, "Mesaja doğrudan yanıt"
            except Exception:
                pass

        # 4. Trigger keywords (e.g. "baron", "asil baron", display_name)
        triggers = [self.bot_info.key.lower(), self.bot_info.display_name.lower()]
        for al in self.bot_info.aliases:
            triggers.append(al.lower().replace("_", " "))
        if self.bot_info.key == "baron":
            triggers.extend(["asil baron", "asilbaron", "baron abi", "baron bey", "baronbaba"])

        for tr in triggers:
            if re.search(rf"\b{re.escape(tr)}\b", text_lower):
                return True, f"'{tr}' anahtar kelimesi"

        return False, ""

    @staticmethod
    def _process_spin(text: str) -> str:
        """Processes spin-syntax like {A|B|C} into a random choice."""
        pattern = re.compile(r"\{([^{}]+)\}")
        while pattern.search(text):
            text = pattern.sub(lambda m: random.choice(m.group(1).split("|")), text)
        return text

    AGGRESSIVE_KEYWORDS = [
        "arayış", "arayis", "arayan", "tanış", "tanis", "tanışalım", "tanisalim", "arkadaş", "arkadas",
        "sohbet", "muhabbet", "selam", "slm", "merhaba", "mrb", "naber", "nbr",
        "bayan", "kız", "kiz", "kızlar", "kizlar", "aktif", "pasif", "çift", "cift",
        "dm", "özel", "ozel", "yazın", "yazin", "yaz bana", "mesaj at", "ulaş", "ulas", "bekliyorum",
        "istanbul", "ankara", "izmir", "bursa", "antalya",
        "video", "vip", "link", "ücretli", "ucretli",
        "canım sıkıldı", "canim sikildi", "sıkıldım", "sikildim", "kim var", "ses verin", "kimse yok mu", "burada mısınız"
    ]

    def _check_aggressive_match(self, text: str) -> Optional[str]:
        """Check if message matches aggressive arayış/dating/chat keywords."""
        if not text or text.startswith("/") or len(text) > 300:
            return None
        text_lower = text.lower()
        for kw in self.AGGRESSIVE_KEYWORDS:
            if re.search(rf"\b{re.escape(kw)}\b", text_lower):
                return kw
        return None

    async def _add_user_to_contacts(self, user: Any) -> bool:
        """Add user to Telegram contacts to prevent spam restrictions and enable seamless DM communication."""
        if not self.client or not user:
            return False
        user_id = getattr(user, "id", None)
        access_hash = getattr(user, "access_hash", None)
        if not user_id or access_hash is None:
            return False

        try:
            input_user = InputUser(user_id=user_id, access_hash=access_hash)
            first_name = (getattr(user, "first_name", "") or "Dost")[:30]
            last_name = (getattr(user, "last_name", "") or "")[:30]
            await self.client(
                AddContactRequest(
                    id=input_user,
                    first_name=first_name,
                    last_name=last_name,
                    phone="",
                    add_phone_privacy_exception=False,
                )
            )
            self.stats["contacts_added"] += 1
            print(f"📇 [{self.bot_info.display_name}] Kullanıcı Telegram rehberine eklendi: {first_name} ({user_id})")
            return True
        except Exception as exc:
            logger.debug(f"[{self.bot_info.key}] Contact ekleme atlandı/başarısız ({user_id}): {exc}")
            return False

    async def _get_writable_groups(self) -> List[Dict[str, Any]]:
        """Fetch active writable groups from database, client dialogs, or shared campaign catalog."""
        groups: List[Dict[str, Any]] = []
        seen_ids: Set[int] = set()

        # 1. Groups registered to this bot in tenant_bot_groups
        try:
            with sqlite3.connect(str(ROOT_DIR / "gavatcore_v2.db")) as conn:
                conn.row_factory = sqlite3.Row
                cur = conn.cursor()
                bot_row = cur.execute(
                    "SELECT id FROM tenant_bots WHERE is_active=1 AND (lower(bot_name) LIKE ? OR phone LIKE ?) LIMIT 1",
                    (f"%{self.bot_info.key}%", f"%{self.bot_info.phone or 'xyz'}%")
                ).fetchone()
                bot_id = bot_row["id"] if bot_row else 1
                rows = cur.execute(
                    """SELECT telegram_group_id, group_title 
                       FROM tenant_bot_groups 
                       WHERE bot_id = ? AND can_send_messages = 1 AND is_active = 1""",
                    (bot_id,)
                ).fetchall()
                for r in rows:
                    gid = int(r["telegram_group_id"])
                    if gid not in seen_ids:
                        seen_ids.add(gid)
                        groups.append({"chat_id": gid, "title": r["group_title"] or f"Grup {gid}"})
        except Exception as e:
            logger.debug(f"DB get writable groups failed: {e}")

        # 2. Groups the client has actually joined in Telegram dialogs
        if self.client and self.client.is_connected():
            try:
                dialogs = await self.client.get_dialogs()
                for d in dialogs:
                    if (d.is_group or d.is_channel) and not getattr(d.entity, "broadcast", False):
                        gid = int(d.id)
                        if gid not in seen_ids:
                            seen_ids.add(gid)
                            groups.append({"chat_id": gid, "title": d.title or f"Grup {gid}"})
            except Exception as d_err:
                logger.debug(f"iter_dialogs fallback failed: {d_err}")

        # 3. Fallback to all shared writable groups in database if still empty
        if not groups:
            try:
                with sqlite3.connect(str(ROOT_DIR / "gavatcore_v2.db")) as conn:
                    conn.row_factory = sqlite3.Row
                    cur = conn.cursor()
                    rows = cur.execute(
                        """SELECT telegram_group_id, group_title 
                           FROM tenant_bot_groups 
                           WHERE can_send_messages = 1 AND is_active = 1"""
                    ).fetchall()
                    for r in rows:
                        gid = int(r["telegram_group_id"])
                        if gid not in seen_ids:
                            seen_ids.add(gid)
                            groups.append({"chat_id": gid, "title": r["group_title"] or f"Grup {gid}"})
            except Exception as e:
                logger.debug(f"DB global groups fallback failed: {e}")

        # 4. Fallback to config/baron_campaign.json if needed
        if not groups and self.bot_info.key == "baron":
            camp_path = ROOT_DIR / "config/baron_campaign.json"
            if camp_path.exists():
                try:
                    data = json.loads(camp_path.read_text(encoding="utf-8"))
                    for g in data.get("broadcast", {}).get("groups", []):
                        if g.get("permission_confirmed"):
                            gid = int(g["id"])
                            if gid not in seen_ids:
                                seen_ids.add(gid)
                                groups.append({"chat_id": gid, "title": g.get("title", "")})
                except Exception:
                    pass
        return groups

    def _get_poetic_messages(self) -> List[str]:
        """Load poetic engaging messages from persona JSON."""
        persona_path = ROOT_DIR / f"data/personas/{self.bot_info.key}.json"
        if not persona_path.exists():
            persona_path = ROOT_DIR / "data/personas/baron.json"
        if persona_path.exists():
            try:
                p_data = json.loads(persona_path.read_text(encoding="utf-8"))
                engaging = p_data.get("engaging_messages", [])
                if isinstance(engaging, list) and engaging:
                    return [m for m in engaging if isinstance(m, str) and m.strip()]
            except Exception:
                pass
        return [
            "Gece uzun; sıradan sohbetlere ayıracak kadar değil. Bayanlar DM",
            "Bazı kapılar anahtarla değil, doğru soruyla açılır. Sen hangisini sorardın? Bayanlar DM",
            "Bir yabancının sana anlatabileceği en güzel sır ne olurdu? Bayanlar DM",
            "Şehrin bütün ışıkları sönse, hangi hikâyen parlamaya devam ederdi? Bayanlar DM",
            "Kahveni nasıl içtiğini değil, hangi hayalini yarım bıraktığını merak ediyorum. Bayanlar DM",
            "Bazı karşılaşmalar tesadüf diye başlar, unutulmaz diye biter. Bayanlar DM",
            "Bana herkesin bildiği adını değil, kimsenin bilmediği bir yanını anlat. Bayanlar DM",
            "En güzel sır, güvenle anlatılabilendir. Önce sohbetten başlayalım. Bayanlar DM",
            "Kalabalıkta bile kendi ritmini koruyan biriysen, tanışmak isterim. Bayanlar DM"
        ]

    def _get_promo_templates(self) -> List[str]:
        """Generate punchy, creative sales templates tailored to arayış groups highlighting GavatCore Satış Botu."""
        key = self.bot_info.key.lower()
        handle = self.bot_info.raw_persona.get("telegram_handle") or (f"@{self.me_user.username}" if self.me_user and self.me_user.username else "")

        templates: List[str] = []

        if key in ("baron", "asil_baron", "baronbaba"):
            h = handle or "@SiyahKare"
            templates.extend([
                (
                    "👑 Arayış gruplarında saatlerce IBAN peşinde koşup dekont beklemek ameleliktir 🥃.\n"
                    "Kendi dijital ürününü veya VIP kanalını GavatCore Satış Botu'na bağla; Telegram Stars ile anında ödemeni al, içerik otomatik teslim edilsin ⚡\n"
                    "👉 İncele & Başla: https://t.me/gawatbababot/"
                ),
                (
                    "💼 IBAN kovalama, sahte dekont bekleme devri kapandı. Stars bas, VIP veya medya anında teslim edilsin 👑.\n"
                    "Kanalını ve grubunu otomatik satış makinesine çevirmek için:\n"
                    "👉 https://t.me/gawatbababot/"
                ),
                (
                    "⭐ Telegram Stars ile güvenli satış devri başladı.\n"
                    "Müşteri Telegram içinde öder, arşivine veya VIP grubuna anında erişir 🚀.\n"
                    "👉 Botu Aç & İncele: https://t.me/gawatbababot/"
                ),
                (
                    "🥃 Boş lakırdı yok; kaliteli kazanç var. Telegram'da içerik, arşiv veya VIP satıyorsan manuel amelelik yapma.\n"
                    f"Özel danışmanlık için DM: {h} | Otomatik Satış Sistemi: https://t.me/gawatbababot/ ⚡"
                ),
            ])
        elif key in ("lara", "yayincilara", "yayincilaraniz"):
            h = handle or "@yayincilaraniz"
            templates.extend([
                (
                    "vip’i iban kuyruğuna bırakma yakışıklı, stars’la gelsin 😌✨\n"
                    "içerik anında, muhabbet bozulmadan teslim edilsin 💋\n"
                    "👉 https://t.me/gawatbababot/"
                ),
                (
                    "🔥 Kızlar ve yayıncılar! Tek tek IBAN atmaktan, sahte dekontlarla uğraşmaktan sıkılmadınız mı?\n"
                    "GavatCore Satış Botu ile arşivini ve VIP kanalını Stars ile anında sat, bot otomatik teslim etsin 😘✨\n"
                    "👉 https://t.me/gawatbababot/"
                ),
                (
                    "✨ Arayış gruplarında kaybolma aşkım! Kendi kanalını otomatik satış makinesine dönüştür 💕\n"
                    "Müşterin Stars ile tek tıkla alsın, sen keyfine bak 😉 Otomatik teslimat:\n"
                    "👉 https://t.me/gawatbababot/"
                ),
                (
                    f"💋 Hem Lara'nın VIP Dünyası ({h}) hem de otomatik dijital ürün satışı! 🔥\n"
                    "Ödeme dekontu peşinde koşmadan Stars ile otomatik satış yap:\n"
                    "👉 https://t.me/gawatbababot/"
                ),
            ])
        elif key in ("babagavat", "gawatbaba", "baba_gavat"):
            h = handle or "@babagawat"
            templates.extend([
                (
                    "👑 Pavyonun kralı burada moruk! Kız bağlantısı, dijital arşiv veya VIP grup arıyorsan boşuna gezme 💎.\n"
                    "Telegram Stars ile anında öde, içeriği veya erişimi bot otomatik teslim etsin ⚡\n"
                    "👉 GavatCore Satış & Teslimat: https://t.me/gawatbababot/"
                ),
                (
                    "🔥 Güvenilir arşiv ve VIP gruplar için saatlerce dekont ameleliği yapma evlat.\n"
                    "GavatCore Satış Botu ile tek tıkla Stars bas, arşiv veya VIP erişimi cebine gelsin 🚀\n"
                    "👉 https://t.me/gawatbababot/"
                ),
            ])
        else:
            templates.extend([
                (
                    "🚀 **GavatCore ile Telegram kanalını satış kanalına dönüştür.**\n"
                    "⭐ Telegram Stars ile ödeme al\n"
                    "🔐 Lisans ve içerikleri otomatik teslim et\n"
                    "👉 https://t.me/gawatbababot/"
                ),
            ])

        # Short general arayış-optimized campaign messages
        templates.extend([
            (
                "⭐ **Telegram Stars ile Satış Dönemi Başladı!** ⭐\n"
                "Dekont bekleme yok, link peşinde koşma yok.\n"
                "Müşteri öder, bot anında içeriği veya VIP erişimini teslim eder ⚡\n"
                "👉 Botu Aç: https://t.me/gawatbababot/"
            ),
            (
                "📦 **Dijital Ürün, Arşiv ve VIP Üyelik Satışı** 📦\n"
                "GavatCore Satış Botu ile ödemelerini Stars ile topla, müşteri beklemeden teslim alsın 🚀\n"
                "👉 https://t.me/gawatbababot/"
            ),
        ])

        return templates

    async def _auto_expand_groups(self) -> int:
        """Gradually join new public supergroups from database catalog to expand broadcast reach safely."""
        if not self.client or not self.client.is_connected():
            return 0
        try:
            with sqlite3.connect(str(ROOT_DIR / "gavatcore_v2.db")) as conn:
                conn.row_factory = sqlite3.Row
                cur = conn.cursor()
                rows = cur.execute(
                    """SELECT DISTINCT group_username, group_title, telegram_group_id 
                       FROM tenant_bot_groups 
                       WHERE group_username IS NOT NULL AND group_username != '' AND can_send_messages = 1
                       LIMIT 40"""
                ).fetchall()

            if not rows:
                return 0

            existing_dialog_ids = set()
            try:
                dialogs = await self.client.get_dialogs()
                for d in dialogs:
                    if d.is_group or d.is_channel:
                        existing_dialog_ids.add(int(d.id))
            except Exception:
                pass

            joined_count = 0
            for r in rows:
                gid = int(r["telegram_group_id"])
                username = str(r["group_username"]).lstrip("@").strip()
                if gid in existing_dialog_ids or not username:
                    continue

                try:
                    from telethon.tl.functions.channels import JoinChannelRequest
                    await self.client(JoinChannelRequest(username))
                    joined_count += 1
                    print(f"🌱 [{self.bot_info.display_name}] Kampanya Büyüyor: Yeni Gruba Katıldı -> @{username} ({r['group_title']})")
                    if joined_count >= 2:
                        break
                    await asyncio.sleep(15)
                except FloodWaitError as fwe:
                    logger.debug(f"FloodWait joining @{username}: {fwe.seconds}s")
                    break
                except Exception as e:
                    logger.debug(f"Could not join @{username}: {e}")
            return joined_count
        except Exception as exc:
            logger.debug(f"Auto-expand groups failed: {exc}")
            return 0

    async def _generate_ai_promo_message(self, chat_id: int, chat_title: str, wave: int = 1) -> Optional[str]:
        """Analyze recent group messages and generate a creative, non-overwhelming arayış campaign pitch via Grok."""
        recent_texts = []
        try:
            if self.client:
                async for m in self.client.iter_messages(chat_id, limit=5):
                    t = getattr(m, "text", "") or ""
                    if t and len(t) > 3 and not t.startswith("http"):
                        recent_texts.append(t[:80])
        except Exception:
            pass

        context_summary = " | ".join(recent_texts) if recent_texts else "Arayış ve sohbet ortamı"

        # Rotate wave themes to build escalating urgency and variety
        wave_themes = [
            "Telegram Stars ile anında ödeme & otomatik teslimat (IBAN/dekont kuyruğuna ve ameleliğe son)",
            "Kanalını ve grubunu tek tıkla otomatik satış makinesine çevir, manuel teslimatla uğraşma",
            "VIP grup üyelikleri, özel arşivler ve medya satışı yapanlar için otomatik dijital teslimat",
            "Sahte dekontlarla uğraşmadan Telegram içinden Stars ile güvenli satış yapma devri",
        ]
        chosen_theme = wave_themes[(wave - 1) % len(wave_themes)]

        try:
            from services.ai.grok_client import GrokClient
            grok = GrokClient()
            if not grok.is_configured:
                return None

            char_name = self.bot_info.display_name
            key = self.bot_info.key.lower()
            tone = "flörtöz, cilveli, neşeli ve samimi" if "lara" in key else "karizmatik, zeki, esprili ve masanın lideri"

            system_prompt = (
                f"Sen {char_name} adlı Telegram karakterisin. Üslubun {tone}.\n"
                f"Telegram arayış/sohbet grubunda çok boğmayan, samimi, yaratıcı ve dikkat çekici bir kampanya mesajı yazacaksın.\n"
                f"DALGA ODAĞI: {chosen_theme}\n"
                f"HEDEF: GavatCore Satış Botu'nu (https://t.me/gawatbababot/) öne çıkarmak.\n"
                f"KURALLAR:\n"
                f"1. En fazla 2-3 kısa satır! Asla uzun destan yazma, insanları boğma.\n"
                f"2. Arayış grubunun diline, havasına ve enerjisine tam otursun.\n"
                f"3. Mutlaka sonuna linki ekle: https://t.me/gawatbababot/\n"
                f"4. Asla ahlak dersi verme, vaaz verme veya robotik kurumsal konuşma."
            )
            user_prompt = f"Grup: {chat_title}. Ortam havası: {context_summary}. Dalga #{wave} için vurucu tanıtım mesajı yaz."
            reply = await grok.generate_reply(system_prompt=system_prompt, user_text=user_prompt)
            if reply and "t.me/gawatbababot" in reply and len(reply.splitlines()) <= 5:
                return reply.strip()
        except Exception as e:
            logger.debug(f"AI promo generation failed: {e}")
        return None

    def _mark_group_unwritable(self, group_id: int) -> None:
        """Mark a group as unwritable in memory and database if banned or no permission."""
        if not hasattr(self, "_unwritable_groups"):
            self._unwritable_groups = set()
        self._unwritable_groups.add(group_id)
        try:
            with sqlite3.connect(str(ROOT_DIR / "gavatcore_v2.db")) as conn:
                conn.execute(
                    "UPDATE tenant_bot_groups SET can_send_messages = 0 WHERE telegram_group_id = ?",
                    (group_id,)
                )
        except Exception:
            pass

    async def _send_poetic_reply(self, event: Any, sender: Any, reply_text: str) -> None:
        """Send a poetic reply to group and record to logs."""
        if not reply_text or not self.client:
            return
        if self.is_chat_paused(event.chat_id):
            return
        try:
            self._recent_logged_outgoing[reply_text] = time.time()
            await self.client.send_message(event.chat_id, reply_text, reply_to=event.id)
            sender_name = getattr(sender, "first_name", "Kullanıcı")
            chat_title = getattr(getattr(event, "chat", None), "title", "Grup")
            print(f"💬 [{self.bot_info.display_name}] [Attığımız Yanıt ({chat_title}) -> {sender_name}]: \"{reply_text[:65]}\"")
            try:
                await self.db.record_conversation_log(
                    bot_key=self.bot_info.key,
                    chat_type="group",
                    chat_id=event.chat_id,
                    chat_title=chat_title,
                    user_id=getattr(sender, "id", 0),
                    user_name=sender_name,
                    username=getattr(sender, "username", None),
                    message_text=getattr(event, "raw_text", "") or getattr(event, "text", "") or "",
                    reply_text=reply_text,
                    ai_engine="poetic_list",
                    status="replied",
                    tenant_id=1
                )
            except Exception:
                pass
        except FloodWaitError as fwe:
            print(f"  ⏳ Telegram FloodWait: {fwe.seconds}s bekleniyor...")
            await asyncio.sleep(fwe.seconds)
        except (ChannelPrivateError, ChannelInvalidError, ChatAdminRequiredError, UserBannedInChannelError):
            self._mark_group_unwritable(event.chat_id)
        except Exception as e:
            logger.debug(f"Poetic reply send failed: {e}")

    def _load_persona_campaign(self) -> Tuple[List[str], int]:
        key = self.bot_info.key
        paths = [
            ROOT_DIR / "data" / "personas" / f"{key}.json",
            ROOT_DIR / "data" / "profiles" / f"{key}.json",
        ]
        if key == "baron":
            paths.insert(0, ROOT_DIR / "data" / "personas" / "asil_baron.json")

        for path in paths:
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except FileNotFoundError:
                continue
            except (OSError, ValueError) as error:
                logger.warning("Yayın personası okunamadı", path=str(path), error=str(error))
                continue
            if not isinstance(data, dict):
                continue
            for field in ("engaging_messages", "announcement_variants", "announcement_variations"):
                messages = data.get(field)
                if isinstance(messages, list):
                    variants = list(dict.fromkeys(
                        message.strip() for message in messages if isinstance(message, str) and message.strip()
                    ))
                    if variants:
                        break
            else:
                announcement = data.get("announcement_text")
                if not isinstance(announcement, str) or not announcement.strip():
                    continue
                variants = [announcement.strip()]

            config = data.get("bot_config")
            seconds = config.get("persona_wave_interval_sec") if isinstance(config, dict) else None
            interval = max(30, seconds) if type(seconds) is int else self.broadcast_interval
            return variants, interval

        return ["Abi kardeş muhabbeti yapacak kızlar DM"], self.broadcast_interval

    async def _aggressive_promo_loop(self) -> None:
        """Periodic background promotional broadcast loop analyzing groups and pitching GavatCore sales bot."""
        print(f"🚀 [{self.bot_info.display_name}] Akıllı Büyüyen Satış Kampanyası Başlatıldı!")
        wave_interval = self.broadcast_interval
        if self.campaign_type == "persona":
            variants, wave_interval = self._load_persona_campaign()
            message_queue: List[str] = []
            last_message: Optional[str] = None
            logger.info(
                "Persona yayın ayarları yüklendi",
                bot=self.bot_info.key,
                messages=len(variants),
                wave_interval_seconds=min(wave_interval, 60) if self.is_aggressive else 300,
            )
        await asyncio.sleep(15)

        wave_number = 0
        total_lifetime_sent = 0

        while self.is_running and self.client and self.client.is_connected():
            try:
                wave_number += 1

                # 0. Telethon entity önbelleğini ısıt (üye olunan grupların access_hash bilgisini yükle)
                try:
                    await self.client.get_dialogs(limit=200)
                except Exception:
                    pass

                # 1. Her dalga başında güvenli şekilde yeni public gruplara katılarak havuzu büyüt
                await self._auto_expand_groups()

                # 2. Güncel aktif yazılabilir grupları al
                groups = await self._get_writable_groups()
                if not groups:
                    logger.info(f"[{self.bot_info.key}] Yayın için aktif yazılabilir grup bulunamadı.")
                    await asyncio.sleep(120)
                    continue

                templates = self._get_promo_templates()
                random.shuffle(groups)
                sent_count = 0
                total_target = len(groups)
                print(f"\n🌊 [{self.bot_info.display_name}] SATIŞ KAMPANYASI DALGASI #{wave_number} BÜYÜYEREK BAŞLATILDI! 🚀")
                print(f"🎯 Hedef: {total_target} Grup | Öncelik: GavatCore Satış Botu (Stars & Otomasyon)")

                for grp in groups:
                    if not self.is_running or not self.client or not self.client.is_connected():
                        break

                    chat_id = grp["chat_id"]
                    if hasattr(self, "_unwritable_groups") and chat_id in self._unwritable_groups:
                        continue
                    if self.is_chat_paused(chat_id):
                        continue
                    chat_title = grp.get("title", f"Grup {chat_id}")
                    chat_username = grp.get("username", "")

                    if self.campaign_type == "persona":
                        from services.telegram.stars_migration_campaign import record_outreach
                        if not message_queue:
                            message_queue = variants.copy()
                            random.shuffle(message_queue)
                            if len(message_queue) > 1 and message_queue[-1] == last_message:
                                message_queue[0], message_queue[-1] = message_queue[-1], message_queue[0]
                        msg_text = message_queue.pop()
                        last_message = msg_text
                        grp_lang = "tr"
                        engine_label = f"Persona ({self.bot_info.display_name})"
                    else:
                        # 1. Stars Kampanyası: Dil Tespiti & Mesaj Seçimi
                        from services.telegram.stars_migration_campaign import (
                            detect_language,
                            get_campaign_message,
                            harvest_group_admins,
                            record_outreach,
                            is_already_contacted,
                        )

                        grp_lang = detect_language(title=chat_title, username=chat_username)
                        msg_text = get_campaign_message(grp_lang, campaign_type=self.campaign_type)
                        campaign_label = "Vekil Kampanyası" if self.campaign_type == "vekil" else "Stars Kampanyası"
                        engine_label = f"{campaign_label} ({grp_lang.upper()})"

                        # 2. Grup Yöneticilerini / Kanal Sahiplerini Bul ve DM Sırasına Ekle
                        try:
                            entity = await self.client.get_input_entity(chat_id)
                            admins = await harvest_group_admins(self.client, entity)
                            new_admins = 0
                            for admin in admins:
                                if not is_already_contacted(admin["id"], target_type="admin_dm"):
                                    await self.admin_outreach_queue.put({
                                        "admin": admin,
                                        "group_id": chat_id,
                                        "group_title": chat_title,
                                        "lang": grp_lang,
                                    })
                                    new_admins += 1
                            if new_admins > 0:
                                print(f"👥 [{self.bot_info.display_name}] [{chat_title}] {new_admins} yönetici/sahip bulundu -> DM sırasına eklendi.")
                        except Exception as h_err:
                            logger.debug(f"Admin harvest failed for {chat_title}: {h_err}")

                    try:
                        target_entity: Any = chat_id
                        try:
                            target_entity = await self.client.get_input_entity(chat_id)
                        except ValueError:
                            if chat_username:
                                target_entity = await self.client.get_input_entity(chat_username)
                            else:
                                raise
                        self._recent_logged_outgoing[msg_text] = time.time()
                        await self.client.send_message(target_entity, msg_text)
                        sent_count += 1
                        total_lifetime_sent += 1
                        self.stats["promo_broadcasts_sent"] += 1
                        record_outreach(
                            target_type="group",
                            target_id=chat_id,
                            target_username=chat_username,
                            target_name=chat_title,
                            source_group_id=chat_id,
                            source_group_title=chat_title,
                            language=grp_lang,
                            message_text=msg_text,
                            status="sent",
                            sent_by_bot=self.bot_info.key,
                        )
                        print(f"📢 [{self.bot_info.display_name}] [{engine_label} -> {chat_title}] ({sent_count}/{total_target}): \"{msg_text}\"")

                        try:
                            await self.db.record_conversation_log(
                                bot_key=self.bot_info.key,
                                chat_type="group",
                                chat_id=chat_id,
                                chat_title=chat_title,
                                user_id=0,
                                user_name=f"Kampanya Dalgası #{wave_number}",
                                username=None,
                                message_text="[Akıllı Kampanya Yayını]",
                                reply_text=msg_text,
                                ai_engine=engine_label,
                                status="broadcast",
                                tenant_id=1
                            )
                        except Exception:
                            pass

                    except FloodWaitError as fwe:
                        print(f"  ⏳ Telegram FloodWait: {fwe.seconds}s bekleniyor...")
                        await asyncio.sleep(fwe.seconds)
                    except (ChannelPrivateError, ChannelInvalidError, ChatAdminRequiredError, UserBannedInChannelError):
                        self._mark_group_unwritable(chat_id)
                        print(f"  ⚠️ Yazma izni yok/atıldık -> {chat_title}")
                        continue
                    except Exception as send_err:
                        err_str = str(send_err)
                        if "Could not find the input entity" in err_str:
                            self._mark_group_unwritable(chat_id)
                            print(f"  ⚠️ Grup session'da bulunamadı, atlanıyor -> {chat_title}")
                            continue
                        elif "You can't write in this chat" in err_str or "CHAT_WRITE_FORBIDDEN" in err_str:
                            self._mark_group_unwritable(chat_id)
                            print(f"  ⚠️ Yazma izni yok, atlanıyor -> {chat_title}")
                            continue
                        elif "An invalid Peer was used" in err_str or "PEER_ID_INVALID" in err_str:
                            self._mark_group_unwritable(chat_id)
                            print(f"  ⚠️ Geçersiz peer/grup, atlanıyor -> {chat_title}")
                            continue
                        else:
                            print(f"  ⚠️ Yayın hatası ({chat_title}): {send_err}")

                    # Agresif modda tüm botlar (Baron, GawatBaba, Lara) aynı yüksek frekansta yayın yapar
                    if self.is_aggressive:
                        step_delay = random.uniform(6.0, 12.0)
                    else:
                        step_delay = random.uniform(120.0, 180.0)
                    print(f"⏱️ [{self.bot_info.display_name}] Sonraki grup yayını için {int(step_delay)}s bekleniyor...")
                    await asyncio.sleep(step_delay)

                # Dalga bittiğinde dinlenme
                wave_rest = float(min(wave_interval, 60)) if self.is_aggressive else 300.0
                print(
                    f"\n✨ [{self.bot_info.display_name}] Satış Kampanyası Dalgası #{wave_number} Tamamlandı!\n"
                    f"📊 Bu Dalgada: {sent_count}/{total_target} grup | Kümülatif Toplam: {total_lifetime_sent} yayın\n"
                    f"🌊 Dalga büyüyerek devam ediyor... Sonraki Dalga #{wave_number + 1} için {int(wave_rest)}s bekleniyor...\n"
                )
                await asyncio.sleep(wave_rest)

            except Exception as loop_err:
                logger.error(f"[{self.bot_info.key}] Promo loop error: {loop_err}")
                await asyncio.sleep(180)

    async def _admin_outreach_loop(self) -> None:
        """Safely process queued group/channel admins and deliver Stars migration pitch via DM."""
        await asyncio.sleep(15)  # Wait for initial connections
        while self.is_running and self.client and self.client.is_connected():
            try:
                admin_item = await self.admin_outreach_queue.get()
                if self.daily_dm_count >= self.max_daily_dms:
                    logger.info(f"[{self.bot_info.key}] Günlük güvenli DM limitine ({self.max_daily_dms}) ulaşıldı. Kalan adminler bekletiliyor.")
                    await asyncio.sleep(3600)
                    continue

                from services.telegram.stars_migration_campaign import send_stars_admin_dm
                success, status = await send_stars_admin_dm(
                    client=self.client,
                    admin_info=admin_item["admin"],
                    source_group_id=admin_item["group_id"],
                    source_group_title=admin_item["group_title"],
                    bot_key=self.bot_info.key,
                    lang=admin_item.get("lang"),
                    campaign_type=self.campaign_type,
                )
                if success:
                    self.daily_dm_count += 1
                    admin_user = admin_item["admin"].get("username") or admin_item["admin"]["id"]
                    print(f"📩 [{self.bot_info.display_name}] [Admin DM Başarılı] -> @{admin_user} ({admin_item['admin'].get('name')}) [Grup: {admin_item['group_title']}] [Günlük: {self.daily_dm_count}/{self.max_daily_dms}]")
                elif status == "peer_flood":
                    print(f"⚠️ [{self.bot_info.display_name}] Telegram DM limiti (PeerFlood) bildirildi, DM çıkışı 2 saat durduruluyor.")
                    await asyncio.sleep(7200)

                # Safe spacing between DMs: 25-45 seconds
                await asyncio.sleep(random.uniform(25.0, 45.0))
            except asyncio.CancelledError:
                break
            except Exception as exc:
                logger.debug(f"Admin outreach loop error: {exc}")
                await asyncio.sleep(30)

    async def _handle_group(
        self,
        event: Any,
        sender: Any,
        text: str,
        addressed_info: Optional[Tuple[bool, str]] = None,
    ) -> None:
        """Dispatch group messages: always reply if addressed, selectively pick poetic reply for chatter."""
        bot_username = getattr(self.me_user, "username", "") or self.bot_info.key

        try:
            from services.telegram.unified_bot_handler import unified_bot_handler
            handled = await unified_bot_handler.handle_group_message(
                client=self.client,
                event=event,
                bot_username=bot_username,
                bot_key=self.bot_info.key,
            )
            if handled:
                return
        except (ChannelPrivateError, ChannelInvalidError, ChatAdminRequiredError, UserBannedInChannelError):
            return
        except Exception as exc:
            logger.debug(f"[{self.bot_info.key}] UnifiedBotHandler Group fallback: {exc}")

        # 1. Direct address check ("Sadece mention, etiket veya bota doğrudan yanıt varsa cevap ver")
        if addressed_info is not None:
            addressed, reason = addressed_info
        else:
            addressed, reason = await self._is_addressed_to_bot(event, text)

        if not addressed:
            # Grupta insanların mesajlarına yanıt üretilmez, sadece reklam döngüsü çalışır.
            return

        chat_title = getattr(getattr(event, "chat", None), "title", "Grup")
        sender_name = getattr(sender, "first_name", "Kullanıcı")

        # Spam-aware DM/contact redirect logic
        if self.is_spam_aware:
            if re.search(r'(?i)\b(dm|özel|ozel|mesaj|yaz|ulaş|ulas|tanış|tanis|numara)\b', text):
                added = await self._add_user_to_contacts(sender)
                name_str = sender_name or "dostum"
                if added:
                    dm_redirect_msg = f"Rehberime ekledim {name_str}. DM kutum açık, özelden yazabilirsin."
                else:
                    dm_redirect_msg = f"DM kutum açık {name_str}, profilden doğrudan yazabilirsin."
                print(f"🛡️ [{self.bot_info.display_name}] Spam-Aware DM Yönlendirme [{chat_title}] -> {sender_name}")
                await self._send_poetic_reply(event, sender, dm_redirect_msg)
                return

        print(f"🎯 [{self.bot_info.display_name}] Bota doğrudan seslenildi / mention [{reason}] [{chat_title}] -> GROK ile yanıt üretiliyor...")
        await self._respond_with_ai(event, sender, text, is_group=True, force_addressed=True)
        return

    async def _respond_with_ai(self, event: Any, sender: Any, text: str, is_group: bool = False, force_addressed: bool = False) -> None:
        """Generate cheerful, flirtatious, creative response via Grok (xAI) or character JSON templates."""
        sender_name = getattr(sender, "first_name", "dostum")
        char_key = self.bot_info.key.lower()

        # Character JSON template replies for realistic fallback
        template_replies = list(self.bot_info.raw_persona.get("template_replies", []))
        if not template_replies:
            template_replies = self._get_poetic_messages()

        menu_info = self.bot_info.raw_persona.get("services_menu", "")
        h = self.bot_info.raw_persona.get("telegram_handle") or (f"@{self.me_user.username}" if self.me_user and self.me_user.username else "")

        # Distinct character personas (flirtatious, cheerful, witty, non-preachy)
        if "lara" in char_key:
            persona_style = (
                "Sen Yayıncı Lara'sın (@yayincilaraniz). Enerjik, samimi, flörtöz, neşeli, tatlı ve baştan çıkarıcı bir yayıncısın.\n"
                "ASLA insanlara ders verme, ahlak hocalığı, yasaklama veya vaaz verme! Tersleme ve kabalık yapma.\n"
                "Her zaman tatlı, esprili, flörtöz, cilveli, kıpır kıpır ve dikkat çekici ol. Bol emoji kullan (😘, 😉, ✨, 🔥, 💋).\n"
                "Örnek tarzın:\n"
                "- 'Canım yayına girmek üzereyim ama aklım sende kaldı 😉'\n"
                "- 'Bana böyle yazarsan şımarırım ama... Devam et 💋'\n"
                "- 'Selam tatlım, seni görmek ne güzel ✨'\n"
                "- 'VIP kanalımda bugün çok özel şeyler paylaştım, kaçırma derim 🔥'\n"
                "VIP ve özel şov sorulduğunda şirin ve cilveli bir dille DM'e davet et."
            )
        elif "baron" in char_key:
            persona_style = (
                "Sen Baron'sun (@SiyahKare) — GavatCore'un lideri. Özgüvenli, karizmatik, esprili, zeki ve dikkat çekici bir karaktersin.\n"
                "ASLA insanlara ders verme, vaaz verme, tersleme, azarlama veya ahkam kesme! Kibirli ya da öğretmen gibi konuşma.\n"
                "Neşeli, cool, esprili, yaratıcı, kendinden emin ve dikkat çekici konuş (💼, 👑, 🥃, ⚡).\n"
                "Örnek tarzın:\n"
                "- 'Net ve kararlı konuşanları severim, masaya ne koyuyorsun onu anlat 💼'\n"
                "- 'Zaman en kıymetli sermaye şampiyon, sadede gel 🥃'\n"
                "- 'Kartlarını açık oyna, zirvede yer kapmak kurallara bağlı 👑'\n"
                "- 'Güzel tespit. Masaya ne koyuyorsun görelim ⚡'\n"
                "İş veya bot sorulursa karizmatik bir dille DM'e davet et veya GavatCore Satış Botu'nu öner."
            )
        elif any(k in char_key for k in ("babagavat", "gawatbaba", "baba_gavat", "gavat")):
            persona_style = self.bot_info.personality_prompt or (
                "Sen GawatBaba'sın (@babagawat): sokak zekâsı yüksek, karizmatik, muzip ve saygılı bir gece rehberisin. "
                "Yetişkin kadınlarla yalnızca karşılıklı ilgi ve açık rıza çerçevesinde, eğlenceli ve baskısız biçimde flört et."
            )
        else:
            persona_style = (
                f"Sen {self.bot_info.display_name} adlı Telegram karakterisin.\n"
                f"Neşeli, eğlenceli, samimi, esprili, yaratıcı ve dikkat çekici ol. Asla ders verir gibi veya vaaz verir gibi konuşma!"
            )

        menu_instruction = (
            f"\nMenü/Fiyat Bilgisi:\n{menu_info}\n"
            f"Fiyat sorulursa tatlı ve net özetle, detay veya güvenli otomatik teslimat için DM ({h}) veya GavatCore Satış Botu (https://t.me/gawatbababot/) öner."
            if menu_info else ""
        )

        recent_context = ""
        if is_group and self.client:
            try:
                recent_list = []
                async for m in self.client.iter_messages(event.chat_id, limit=4):
                    if m.id != getattr(event, "id", 0) and m.text and len(m.text) > 3:
                        s_name = getattr(getattr(m, "sender", None), "first_name", "Biri")
                        recent_list.append(f"{s_name}: {m.text[:60]}")
                if recent_list:
                    recent_context = f"\n[Gruptaki Son Konuşmaların Havası]: {' | '.join(recent_list[-3:])}"
            except Exception:
                pass

        prompt = (
            f"{persona_style}\n"
            f"Kullanıcı ({sender_name}) {'grupta bir mesaj attı' if is_group else 'özelden mesaj attı'}: \"{text}\".{recent_context}\n\n"
            f"KURALLAR:\n"
            f"1. En fazla 1-2 cümle yaz. Kısa, vurucu, eğlenceli ve dikkat çekici olsun.\n"
            f"2. Gruptaki ortamın ve konuşmaların havasına tam uyum sağla. KESİNLİKLE ahlak dersi verme, vaaz verme, azarlama yapma.\n"
            f"3. Neşeli, esprili, flörtöz/karizmatik ve samimi ol. Satış, ürün veya bot konusu geçerse GavatCore Satış Botu'nu öne çıkar.{menu_instruction}"
        )

        reply_text: Optional[str] = None
        engine_used: str = "Template"

        # 1. Primary: GrokClient (xAI Grok)
        try:
            from services.ai.grok_client import GrokClient
            grok = GrokClient()
            if grok.is_configured:
                system_msg = f"{prompt}\nKullanıcı: {sender_name}. Türkçe ve karakterine uygun neşeli yanıt ver."
                reply_text = await grok.generate_reply(system_prompt=system_msg, user_text=text)
                if reply_text:
                    engine_used = f"GROK ({grok.model})"
        except Exception as grok_err:
            logger.warning(f"Grok reply error: {grok_err}")

        # 2. Secondary: OpenAI fallback if Grok didn't reply
        if not reply_text:
            try:
                import openai
                api_key = OPENAI_API_KEY or os.getenv("OPENAI_API_KEY", "")
                if api_key:
                    openai.api_key = api_key
                    messages: list[Any] = [
                        {"role": "system", "content": prompt},
                        {"role": "user", "content": f"{sender_name}: {text}"},
                    ]
                    loop = asyncio.get_event_loop()
                    resp = await loop.run_in_executor(
                        None,
                        lambda: openai.chat.completions.create(
                            model="gpt-4o-mini",
                            messages=messages,
                            max_tokens=150,
                            temperature=0.85,
                        ),
                    )
                    content = resp.choices[0].message.content
                    if content:
                        reply_text = content.strip()
                        engine_used = "OpenAI (gpt-4o-mini)"
            except Exception:
                pass

        # Filter out AI safety refusals, preachy scoldings, and moralizing
        refusal_patterns = [
            "illegal", "i will not engage", "i cannot fulfill", "i can't help with that",
            "as an ai", "i'm sorry", "sorry, but", "policy", "guidelines", "inappropriate",
            "i can't engage", "sexual", "erotic", "bu rolü", "bu talebi yerine getiremem",
            "bu tarz paylaşımlar", "konuyu kapat", "ahlak", "yasaktır", "yardımcı olamam",
            "üzgünüm", "yanlış masa", "kapalı kapı", "aracılık yapmı", "ders ver"
        ]
        if reply_text and any(p in reply_text.lower() for p in refusal_patterns):
            reply_text = None

        # Fallback strictly to cheerful, creative character JSON template replies!
        if not reply_text:
            reply_text = random.choice(template_replies)
            engine_used = "Karakter JSON Şablonu"

        if reply_text and self.client:
            if self.is_chat_paused(event.chat_id):
                print(f"🛑 [{self.bot_info.display_name}] [HİBRİT MOD] Yanıt gönderimi durduruldu (Operatör devraldı).")
                return
            self._recent_logged_outgoing[reply_text] = time.time()
            await self.client.send_message(event.chat_id, reply_text, reply_to=event.id if is_group else None)
            chat_title = getattr(getattr(event, "chat", None), "title", "Grup") if is_group else "DM"
            target = f"Grup [{chat_title}]" if is_group else f"DM -> {sender_name}"
            print(f"🧠 [{self.bot_info.display_name}] [{engine_used} Yanıtı {target}]: \"{reply_text[:65]}\"")
            try:
                chat_title = getattr(getattr(event, "chat", None), "title", None) if is_group else None
                await self.db.record_conversation_log(
                    bot_key=self.bot_info.key,
                    chat_type="group" if is_group else "dm",
                    chat_id=event.chat_id,
                    chat_title=chat_title,
                    user_id=getattr(sender, "id", 0),
                    user_name=sender_name,
                    username=getattr(sender, "username", None),
                    message_text=text,
                    reply_text=reply_text,
                    ai_engine=engine_used,
                    status="replied",
                    tenant_id=1
                )
            except Exception:
                pass

    async def start(self) -> None:
        """Start client, register handlers, and keep running."""
        ok, msg = await self.connect_and_validate()
        if not ok:
            raise RuntimeError(f"[{self.bot_info.key}] Başlatılamadı: {msg}")

        self.setup_handlers()
        self.is_running = True
        self.started_at = datetime.now()

        username_str = f"@{self.me_user.username}" if (self.me_user and self.me_user.username) else f"ID:{getattr(self.me_user, 'id', '?')}"
        first_name = getattr(self.me_user, "first_name", "")
        account_info = f"{username_str} ({first_name})" if first_name else username_str
        print(f"⚡ [{self.bot_info.display_name}] Aktif ve dinliyor! Hesap: {account_info} | Mod: {self.mode.upper()}")

        if self.is_spam_aware:
            print(f"🛡️ [{self.bot_info.display_name}] SPAM-AWARE MOD AKTİF: Sıfır spam riski, agresif yayınlar kapalı, güvenli contact & DM yönlendirme devrede!")
        elif self.campaign_active and not self.dry_run:
            self.promo_task = asyncio.create_task(self._aggressive_promo_loop())
            self.admin_outreach_task = asyncio.create_task(self._admin_outreach_loop())
            if self.is_aggressive:
                print(f"🔥 [{self.bot_info.display_name}] AGRESİF MOD AKTİF: Arayış Avcısı ve Otomatik Tanıtım Devrede!")
            else:
                print(f"📢 [{self.bot_info.display_name}] KAMPANYA REKLAM YAYINI & ADMIN DM AKTİF: Otomatik tanıtım döngüsü devrede!")

        assert self.client is not None
        await self.client.run_until_disconnected()

    async def stop(self) -> None:
        """Stop and disconnect client safely."""
        self.is_running = False
        if self.promo_task:
            self.promo_task.cancel()
            self.promo_task = None
        if self.admin_outreach_task:
            self.admin_outreach_task.cancel()
            self.admin_outreach_task = None
        if self.client and self.client.is_connected():
            try:
                await self.client.disconnect()
            except Exception:
                pass
            print(f"🛑 [{self.bot_info.display_name}] Bağlantı güvenle kesildi.")


# ==============================================================================
# 4. GLOBAL ORCHESTRATOR
# ==============================================================================

class GlobalOrchestrator:
    """Orchestrates running multiple BotRunners with process locks and signal handling."""

    def __init__(self, registry: Optional[BotRegistry] = None) -> None:
        self.registry = registry or BotRegistry()
        self.lock_manager = LockManager()
        self.runners: Dict[str, BotRunner] = {}
        self.tasks: List[asyncio.Task] = []
        self._shutdown_event: Optional[asyncio.Event] = None

    def register_signal_handlers(self) -> None:
        """Register SIGINT and SIGTERM handlers for graceful shutdown."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = asyncio.get_event_loop()

        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, lambda: asyncio.create_task(self.shutdown()))
            except (NotImplementedError, AttributeError, RuntimeError):
                # Windows / non-main thread fallback
                try:
                    signal.signal(sig, lambda *_: asyncio.create_task(self.shutdown()))
                except Exception:
                    pass

    async def start_bots(
        self,
        bot_keys: List[str],
        mode: str = "ai",
        dry_run: bool = False,
        aggressive: bool = False,
        interval: int = 180,
        spam_aware: bool = False,
        campaign: bool = False,
        campaign_type: str = "stars",
        no_dm: bool = False,
    ) -> None:
        """Launch specified bots concurrently."""
        self._shutdown_event = asyncio.Event()
        self.register_signal_handlers()

        # Deduplicate and validate
        valid_bots: List[BotInfo] = []
        for raw_key in bot_keys:
            bot = self.registry.get(raw_key)
            if not bot:
                print(f"⚠️ Bilinmeyen bot: '{raw_key}' (mevcut botlar için 'list' komutunu çalıştırın)")
                continue
            valid_bots.append(bot)

        if not valid_bots:
            print("❌ Çalıştırılacak geçerli bot bulunamadı.")
            return

        print(f"🚀 GAVATCore Global Launcher başlatılıyor ({len(valid_bots)} bot seçildi)...")

        # Acquire locks and prepare runners
        for bot in valid_bots:
            if not self.lock_manager.acquire(bot.key):
                print(f"⚠️ [{bot.display_name}] Başka bir işlemde zaten çalışıyor (kilitli). Atlanıyor.")
                continue

            runner = BotRunner(
                bot,
                mode=mode,
                dry_run=dry_run,
                aggressive=aggressive,
                broadcast_interval=interval,
                spam_aware=spam_aware,
                campaign=campaign,
                campaign_type=campaign_type,
                no_dm=no_dm,
            )
            self.runners[bot.key] = runner

            # Create async task
            task = asyncio.create_task(self._safe_run_bot(runner))
            self.tasks.append(task)

        if not self.tasks:
            print("❌ Hiçbir bot başlatılamadı (tüm seçilenler kilitli veya geçersiz).")
            self.lock_manager.release_all()
            return

        # Wait until shutdown event or all tasks complete
        if self._shutdown_event is not None:
            shutdown_task = asyncio.create_task(self._shutdown_event.wait())
            tasks_group: asyncio.Future[Any] = asyncio.gather(*self.tasks, return_exceptions=True)
            done, pending = await asyncio.wait(
                [shutdown_task, tasks_group],
                return_when=asyncio.FIRST_COMPLETED,
            )
            for p in pending:
                p.cancel()

    async def _safe_run_bot(self, runner: BotRunner) -> None:
        """Execute single runner with error isolation."""
        try:
            await runner.start()
        except asyncio.CancelledError:
            pass
        except Exception as e:
            print(f"❌ [{runner.bot_info.display_name}] Çalışma hatası: {e}")
        finally:
            await runner.stop()
            self.lock_manager.release(runner.bot_info.key)

    async def shutdown(self) -> None:
        """Gracefully stop all running bots and release locks."""
        print("\n⏳ Zarif kapatma (graceful shutdown) başlatılıyor...")
        if self._shutdown_event is not None and not self._shutdown_event.is_set():
            self._shutdown_event.set()

        for task in self.tasks:
            if not task.done():
                task.cancel()

        stop_coros = [runner.stop() for runner in self.runners.values() if runner.is_running]
        if stop_coros:
            await asyncio.gather(*stop_coros, return_exceptions=True)

        self.lock_manager.release_all()
        print("✅ Tüm botlar durduruldu ve oturum kilitleri serbest bırakıldı.")


# ==============================================================================
# 5. CLI ACTIONS: LOGIN, LIST, STATUS, TEST-GPT, CLEANUP
# ==============================================================================

async def cli_login(
    bot_key: str,
    code: Optional[str] = None,
    password: Optional[str] = None,
    registry: Optional[BotRegistry] = None,
) -> bool:
    """Interactive or parameter-based Telegram login flow for a bot."""
    reg = registry or BotRegistry()
    bot = reg.get(bot_key)
    if not bot:
        print(f"❌ '{bot_key}' isimli bot bulunamadı. 'list' komutuyla botları inceleyin.")
        return False

    phone = bot.phone
    if not phone:
        phone = input(f"📱 {bot.display_name} için telefon numarası girin (+90...): ").strip()
        if not phone:
            print("❌ Telefon numarası olmadan giriş yapılamaz.")
            return False

    session_stem = str(bot.session_path)
    if session_stem.endswith(".session"):
        session_stem = session_stem[:-8]

    print(f"🔐 [{bot.display_name}] Giriş Akışı Başlatılıyor...")
    print(f"📱 Telefon: {phone}")
    print(f"💾 Session Hedefi: {bot.session_path}")

    client = TelegramClient(
        session_stem,
        TELEGRAM_API_ID,
        TELEGRAM_API_HASH,
        device_model=f"{bot.display_name} Bot",
        system_version="GAVATCore Global v3.0",
        app_version="GavatCore/GlobalLauncher",
    )
    await client.connect()

    if await client.is_user_authorized():
        me = await client.get_me()
        print(f"✅ Bu bot zaten oturum açmış: @{getattr(me, 'username', '—')} (ID: {me.id})")
        await client.disconnect()
        return True

    # Send verification code
    try:
        sent_code = await client.send_code_request(phone)
        print(f"📩 Doğrulama kodu gönderildi ({type(sent_code.type).__name__}).")
    except Exception as e:
        print(f"❌ Kod gönderilemedi: {e}")
        await client.disconnect()
        return False

    # Get code from argument or prompt
    onay_kodu = code
    if not onay_kodu:
        onay_kodu = input("🔑 Telegram onay kodunu girin: ").strip()

    try:
        await client.sign_in(phone, code=onay_kodu)
    except SessionPasswordNeededError:
        print("🔐 İki Adımlı Doğrulama (2FA) şifresi gerekiyor.")
        onay_sifresi = password
        if not onay_sifresi:
            onay_sifresi = input("🔒 2FA Şifresini girin: ").strip()
        try:
            await client.sign_in(password=onay_sifresi)
        except Exception as e:
            print(f"❌ 2FA şifresi kabul edilmedi: {e}")
            await client.disconnect()
            return False
    except Exception as e:
        print(f"❌ Giriş başarısız oldu: {e}")
        await client.disconnect()
        return False

    me = await client.get_me()
    print(f"🎉 Giriş Başarılı! Bot aktif: @{getattr(me, 'username', '—')} (ID: {me.id})")
    await client.disconnect()
    return True


def cli_list(registry: Optional[BotRegistry] = None) -> None:
    """Print formatted table of all discovered bots."""
    reg = registry or BotRegistry()
    bots = reg.list_all()

    print("\n" + "=" * 90)
    print(f"{'BOT KEY':<14} | {'GÖRÜNEN İSİM':<22} | {'TELEFON':<15} | {'SESSION':<12} | {'MOD':<8} | {'ALIASES'}")
    print("=" * 90)

    for b in bots:
        sess_status = f"✅ {b.session_size_kb}KB" if (b.session_exists and b.is_sqlite_valid) else "❌ Yok"
        aliases_str = ", ".join(b.aliases) if b.aliases else "—"
        phone_str = b.phone or "—"
        print(f"{b.key:<14} | {b.display_name[:20]:<22} | {phone_str:<15} | {sess_status:<12} | {b.reply_mode:<8} | {aliases_str}")

    print("=" * 90)
    print(f"Toplam {len(bots)} bot tanımlı ({len(reg.list_active())} tanesinin session dosyası hazır).\n")


def cli_status(registry: Optional[BotRegistry] = None) -> None:
    """Display runtime health, lock status, and session validation."""
    reg = registry or BotRegistry()
    lock_mgr = LockManager()
    bots = reg.list_all()

    print("\n📊 GAVATCore Sistem ve Bot Durumu:")
    print("-" * 60)
    for b in bots:
        running_pid = lock_mgr.get_running_pid(b.key)
        if running_pid is not None:
            pid_str = f"PID {running_pid}" if running_pid > 0 else "Kilitli"
            lock_status = f"🔴 ÇALIŞIYOR ({pid_str})"
        else:
            lock_status = "⚪ Boşta"
        sess_status = "Hazır" if (b.session_exists and b.is_sqlite_valid) else "Giriş Bekliyor"
        print(f"• {b.display_name} ({b.key}):")
        print(f"    - Session: {b.session_path.name} [{sess_status}]")
        print(f"    - Durum: {lock_status}")
    print("-" * 60 + "\n")


def cli_stop(bot_key: str, force: bool = False, registry: Optional[BotRegistry] = None) -> bool:
    """Stop a running bot process."""
    reg = registry or BotRegistry()
    bot = reg.get(bot_key)
    if not bot:
        print(f"❌ Tanımlanamayan bot: '{bot_key}'")
        return False

    lock_mgr = LockManager()
    running_pid = lock_mgr.get_running_pid(bot.key)
    if not running_pid or running_pid <= 0:
        print(f"⚪ [{bot.display_name}] Şu anda çalışan bir süreç tespit edilmedi.")
        return True

    sig = signal.SIGKILL if force else signal.SIGTERM
    sig_name = "SIGKILL" if force else "SIGTERM"
    print(f"🛑 [{bot.display_name}] PID {running_pid} sürecine {sig_name} gönderiliyor...")
    try:
        os.kill(running_pid, sig)
        import time
        for _ in range(10):
            time.sleep(0.5)
            try:
                os.kill(running_pid, 0)
            except OSError:
                break
        try:
            os.kill(running_pid, 0)
            print(f"⚠️ [{bot.display_name}] Süreç henüz sonlanmadı. Zorla durdurmak için: --force kullanın.")
            return False
        except OSError:
            pass
    except ProcessLookupError:
        pass
    except Exception as e:
        print(f"❌ Süreç durdurulamadı: {e}")
        return False

    # Cleanup locks
    lock_mgr.release(bot.key)
    alt_lock = ROOT_DIR / "data" / f"{bot.key}_live.lock"
    if alt_lock.exists():
        try:
            alt_lock.unlink()
        except Exception:
            pass
    print(f"✅ [{bot.display_name}] Başarıyla durduruldu (PID {running_pid}).")
    return True


async def cli_test_gpt(bot_key: str, prompt_text: str = "Merhaba nasılsın?", registry: Optional[BotRegistry] = None) -> None:
    """Test AI reply generation for a specific bot."""
    reg = registry or BotRegistry()
    bot = reg.get(bot_key)
    if not bot:
        print(f"❌ Bot bulunamadı: {bot_key}")
        return

    print(f"\n🧠 [{bot.display_name}] AI Yanıt Testi:")
    print(f"👤 Soru: {prompt_text}")

    runner = BotRunner(bot, mode="ai")
    # Simulate an event-like call
    class DummySender:
        first_name = "TestUser"
        id = 999999

    class DummyEvent:
        chat_id = 999999
        id = 1
        raw_text = prompt_text
        is_private = True
        is_group = False

    sent_replies = []
    class DummyClient:
        async def send_message(self, chat_id: Any, text: str, reply_to: Any = None) -> None:
            sent_replies.append(text)

    runner.client = DummyClient()  # type: ignore
    await runner._respond_with_ai(DummyEvent(), DummySender(), prompt_text)

    if sent_replies:
        print(f"🤖 Yanıt: {sent_replies[0]}\n")
    else:
        print("❌ Yanıt üretilemedi.\n")


# ==============================================================================
# 6. BACKWARD COMPATIBILITY HELPERS
# ==============================================================================

def run_bot(bot_name: str, mode: str = "ai", dry_run: bool = False) -> None:
    """Helper for legacy scripts running a single bot."""
    orchestrator = GlobalOrchestrator()
    asyncio.run(orchestrator.start_bots([bot_name], mode=mode, dry_run=dry_run))


def run_bots(bot_names: List[str], mode: str = "ai", dry_run: bool = False) -> None:
    """Helper for legacy scripts running multiple bots."""
    orchestrator = GlobalOrchestrator()
    asyncio.run(orchestrator.start_bots(bot_names, mode=mode, dry_run=dry_run))


# ==============================================================================
# 7. MAIN CLI ENTRY POINT
# ==============================================================================

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="🚀 GAVATCore Global Bot Launcher — Merkezi Bot Yönetimi ve Başlatıcı",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    subparsers = parser.add_subparsers(dest="command", help="Alt komutlar")

    # list
    subparsers.add_parser("list", help="Sistemdeki tüm botları ve session durumlarını listele")

    # status
    subparsers.add_parser("status", help="Sistem kilitlerini ve bot çalışma durumlarını göster")

    # start
    start_p = subparsers.add_parser("start", help="Bot(ları) başlat")
    start_group = start_p.add_mutually_exclusive_group(required=True)
    start_group.add_argument("--bot", "-b", help="Tek bir bot adı veya aliası (ör. baron, lara, geisha)")
    start_group.add_argument("--bots", help="Virgülle ayrılmış bot listesi (ör. baron,lara,xxxgeisha)")
    start_group.add_argument("--all", "-a", action="store_true", help="Session'ı hazır olan tüm botları başlat")
    start_p.add_argument(
        "--mode",
        "-m",
        choices=["ai", "simple", "dm-only", "aggressive", "spam-aware"],
        default="ai",
        help="Çalışma modu: 'ai' (full AI), 'simple' (sadece log/dinleme), 'dm-only' (sadece DM), 'aggressive' (agresif sohbet avcısı ve periyodik grup yayını), 'spam-aware' (sıfır spam riski, rehbere ekleme ve DM yönlendirme)",
    )
    start_p.add_argument("--aggressive", "-A", action="store_true", help="Agresif mod: Arayış sohbet avcısı ve 146 gruba otomatik tanıtım yayını")
    start_p.add_argument("--campaign", "-C", action="store_true", help="Kampanya modu: Otomatik tanıtım / reklam yayın döngüsünü aktif et")
    start_p.add_argument("--campaign-type", choices=["stars", "vekil", "persona"], default="stars", help="Kampanya mesaj türü (stars, vekil veya persona)")
    start_p.add_argument("--no-dm", action="store_true", help="Gelen DM'lere otomatik yanıt vermeyi kapat (manuel yanıt için)")
    start_p.add_argument("--spam-aware", "-S", action="store_true", help="Spam-Aware mod: Sıfır spam riski, agresif grup yayınını kapatır, bota yazanları rehbere ekler ve DM'e yönlendirir")
    start_p.add_argument("--interval", type=int, default=180, help="Grup yayın döngüleri arası bekleme süresi (saniye, varsayılan: 180)")
    start_p.add_argument("--dry-run", action="store_true", help="Mesaj göndermeden simüle et")

    # login
    login_p = subparsers.add_parser("login", help="Bir bot için Telegram doğrulaması/girişi yap")
    login_p.add_argument("--bot", "-b", required=True, help="Giriş yapılacak bot adı (ör. baron)")
    login_p.add_argument("--code", "-c", help="SMS veya Telegram servis doğrulama kodu")
    login_p.add_argument("--password", "-p", help="2FA şifresi (varsa)")

    # stop
    stop_p = subparsers.add_parser("stop", help="Çalışan bir botu durdur")
    stop_p.add_argument("--bot", "-b", required=True, help="Durdurulacak bot adı (ör. baron)")
    stop_p.add_argument("--force", "-f", action="store_true", help="Zorla durdur (SIGKILL)")

    # cleanup
    subparsers.add_parser("cleanup", help="Stale SQLite session-journal kilitlerini ve lock dosyalarını temizle")

    # test-gpt
    gpt_p = subparsers.add_parser("test-gpt", help="Belirtilen bot için AI yanıtını test et")
    gpt_p.add_argument("--bot", "-b", default="baron", help="Bot adı (varsayılan: baron)")
    gpt_p.add_argument("--prompt", default="Merhaba, nasılsın?", help="Test mesajı")

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    registry = BotRegistry()

    if args.command == "list" or not args.command:
        cli_list(registry)
    elif args.command == "status":
        cli_status(registry)
    elif args.command == "stop":
        cli_stop(args.bot, force=args.force, registry=registry)
    elif args.command == "cleanup":
        cleaned = cleanup_stale_locks()
        print(f"🧹 Temizlik tamamlandı: {cleaned['session_journals']} session-journal, {cleaned['stale_locks']} lock silindi.")
    elif args.command == "login":
        asyncio.run(cli_login(args.bot, code=args.code, password=args.password, registry=registry))
    elif args.command == "test-gpt":
        asyncio.run(cli_test_gpt(args.bot, prompt_text=args.prompt, registry=registry))
    elif args.command == "start":
        target_keys: List[str] = []
        if args.all:
            active_bots = registry.list_active()
            if not active_bots:
                print("⚠️ Oturumu hazır (aktif session'ı olan) bot bulunamadı. Önce 'login' komutunu kullanın.")
                return
            target_keys = [b.key for b in active_bots]
        elif args.bots:
            target_keys = [k.strip() for k in args.bots.split(",") if k.strip()]
        elif args.bot:
            target_keys = [args.bot.strip()]

        orchestrator = GlobalOrchestrator(registry)
        is_spam_aware = getattr(args, "spam_aware", False) or (args.mode == "spam-aware")
        is_aggressive = (getattr(args, "aggressive", False) or (args.mode == "aggressive")) and not is_spam_aware
        is_campaign = getattr(args, "campaign", False)
        campaign_type = getattr(args, "campaign_type", "stars")
        no_dm = getattr(args, "no_dm", False)
        final_mode = "spam-aware" if is_spam_aware else args.mode
        broadcast_interval = getattr(args, "interval", 180)
        asyncio.run(
            orchestrator.start_bots(
                target_keys,
                mode=final_mode,
                dry_run=args.dry_run,
                aggressive=is_aggressive,
                interval=broadcast_interval,
                spam_aware=is_spam_aware,
                campaign=is_campaign,
                campaign_type=campaign_type,
                no_dm=no_dm,
            )
        )


if __name__ == "__main__":
    main()
