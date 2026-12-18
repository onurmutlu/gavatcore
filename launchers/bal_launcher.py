#!/usr/bin/env python3
"""
🍯 Bal — GavatCore persona launcher
===================================

Kullanım:
    python launchers/bal_launcher.py auth    # ilk giriş: SMS/Telegram kodu ile session oluşturur
    python launchers/bal_launcher.py start   # botu çalıştırır (DM'leri dinler, yanıtlar)
    python launchers/bal_launcher.py check   # session geçerli mi kontrol eder
    python launchers/bal_launcher.py groups  # hesabın üye olduğu grupları listeler (spam_groups için)

Ortam değişkenleri (opsiyonel):
    TELEGRAM_LOGIN_CODE, TELEGRAM_2FA_PASSWORD  — auth adımını etkileşimsiz yapmak için
    OPENAI_API_KEY, OPENAI_MODEL                — GPT yanıtları için (yoksa hazır mesajlar kullanılır)
"""

import asyncio
import json
import logging
import os
import random
import sys
import time
from collections import defaultdict, deque
from pathlib import Path
from typing import Any, Deque, Dict, List, cast

ROOT = Path(__file__).resolve().parent.parent
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))

reconfigure = getattr(sys.stdout, "reconfigure", None)
if callable(reconfigure):
    try:
        reconfigure(line_buffering=True)
    except Exception:
        pass
for _name in ("telethon", "telethon.network.mtprotosender", "telethon.network.connection"):
    logging.getLogger(_name).setLevel(logging.WARNING)

from telethon import TelegramClient, events  # noqa: E402
from telethon.errors import (  # noqa: E402
    ChatWriteForbiddenError,
    ChannelPrivateError,
    FloodWaitError,
    SlowModeWaitError,
    UserBannedInChannelError,
)

from config import TELEGRAM_API_HASH, TELEGRAM_API_ID  # noqa: E402

DEFAULT_SLUG = "bal"
DEFAULT_PHONE = "+905377723841"  # yalnızca bal için geriye dönük uyumluluk
HISTORY_LEN = 10          # kişi başına hatırlanan mesaj sayısı
MIN_REPLY_GAP_SEC = 4     # aynı kişiye iki yanıt arası en az bekleme


def log(msg: str) -> None:
    print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}")


def parse_slug(argv: List[str]) -> str:
    """`--slug <ad>` ile başka bir showgirl personası seçilir (data/personas/<ad>.json)."""
    if "--slug" in argv:
        index = argv.index("--slug")
        slug = argv[index + 1] if index + 1 < len(argv) else ""
        if not slug.replace("_", "").isalnum() or not slug.islower():
            print("❌ --slug yalnızca küçük harf, rakam ve _ içerebilir")
            sys.exit(1)
        return slug
    return DEFAULT_SLUG


class BalBot:
    def __init__(self, slug: str = DEFAULT_SLUG) -> None:
        self.slug = slug
        persona_file = ROOT / "data/personas" / f"{slug}.json"
        self.persona: Dict[str, Any] = json.loads(persona_file.read_text(encoding="utf-8"))
        phone = self.persona.get("phone") or (DEFAULT_PHONE if slug == DEFAULT_SLUG else "")
        if not phone:
            print(f"❌ {persona_file.name} içinde telefon numarası yok")
            sys.exit(1)
        self.phone: str = phone
        self.name: str = self.persona.get("display_name", "Bal")
        self.session_path = str(ROOT / "sessions" / f"_{self.phone.replace('+', '')}")
        self.menu: str = self.persona.get("services_menu", "")
        self.fallbacks: List[str] = self.persona.get("reply_messages") or ["Selam! 🍯"]
        self.system_prompt: str = self.persona.get("persona", {}).get("gpt_prompt", "")
        self.max_per_min: int = int(self.persona.get("bot_config", {}).get("max_messages_per_minute", 5))
        self.history: Dict[int, Deque[Dict[str, str]]] = defaultdict(lambda: deque(maxlen=HISTORY_LEN))
        self.last_reply: Dict[int, float] = {}
        self.sent_times: Deque[float] = deque()
        self.spam_on: bool = bool(self.persona.get("autospam")) and bool(self.persona.get("group_spam_enabled"))
        self.spam_groups: List[Any] = list(self.persona.get("spam_groups") or [])
        self.spam_min: int = int(self.persona.get("spam_interval_min", 300))
        self.spam_max: int = int(self.persona.get("spam_interval_max", 600))
        self.quiet: List[int] = list(self.persona.get("spam_quiet_hours") or [])
        self.engaging: List[str] = list(self.persona.get("engaging_messages") or [])
        self.engaging_by_time: Dict[str, List[str]] = dict(self.persona.get("engaging_messages_by_time") or {})
        self.time_slots: Dict[str, List[int]] = dict(self.persona.get("engaging_time_slots") or {})
        self.recent_msgs: Deque[str] = deque(maxlen=max(1, len(self.engaging) // 2))
        self.openai = None
        if self.persona.get("gpt_enhanced") and os.getenv("OPENAI_API_KEY"):
            try:
                from openai import AsyncOpenAI
                self.openai = AsyncOpenAI()
            except Exception as e:  # pragma: no cover
                log(f"⚠️ OpenAI başlatılamadı, hazır mesajlarla devam: {e}")
        self.client = TelegramClient(
            self.session_path, TELEGRAM_API_ID, TELEGRAM_API_HASH,
            device_model=f"{self.name} Bot", system_version="GAVATCore v2.1",
        )

    # ---------- giriş ----------
    async def auth(self) -> None:
        await self.client.connect()
        if await self.client.is_user_authorized():
            log("🔑 Session zaten yetkili.")
        else:
            code = os.getenv("TELEGRAM_LOGIN_CODE")
            pw = os.getenv("TELEGRAM_2FA_PASSWORD")
            log(f"📨 {self.phone} için doğrulama kodu gönderiliyor (Telegram uygulamasına/SMS)...")
            await cast(Any, self.client.start)(
                phone=self.phone,
                code_callback=lambda: code or input("🔢 Kodu girin: "),
                password=pw if pw else lambda: __import__("getpass").getpass("🔐 2FA şifresi: "),
            )
        me: Any = await self.client.get_me()
        log(f"✅ Giriş tamam: @{getattr(me, 'username', None) or '—'} (id {me.id})")
        await self.client.disconnect()

    # ---------- yanıt üretimi ----------
    def _rate_ok(self) -> bool:
        now = time.time()
        while self.sent_times and now - self.sent_times[0] > 60:
            self.sent_times.popleft()
        return len(self.sent_times) < self.max_per_min

    def _system_prompt_for(self, user_name: str) -> str:
        """gpt/prompts/balbot_prompt.py varsa onu, yoksa persona dosyasındaki promptu kullan."""
        try:
            import importlib.util
            spec = importlib.util.spec_from_file_location(
                "balbot_prompt", ROOT / "gpt/prompts/balbot_prompt.py")
            mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
            spec.loader.exec_module(mod)  # type: ignore[union-attr]
            return mod.BalPromptUtils.insertUserName(user_name)
        except Exception:
            return self.system_prompt

    async def _answer(self, uid: int, text: str, user_name: str = "") -> str:
        hist = self.history[uid]
        hist.append({"role": "user", "content": text})
        reply = random.choice(self.fallbacks)
        if self.openai is not None:
            try:
                resp = await self.openai.chat.completions.create(
                    model=os.getenv("OPENAI_MODEL", "gpt-4o-mini"),
                    messages=[{"role": "system", "content": self._system_prompt_for(user_name)}, *hist],
                    max_tokens=150, temperature=0.8,
                )
                reply = (resp.choices[0].message.content or reply).strip()
            except Exception as e:
                log(f"⚠️ GPT hatası, hazır mesaj kullanıldı: {e}")
        hist.append({"role": "assistant", "content": reply})
        return reply

    # ---------- çalışma ----------
    def _acquire_session_lock(self) -> None:
        """Supervisor altında kilit bekçide; tek başına çalışırken kilidi bot alır."""
        if os.getenv("GAVATCORE_SESSION_LOCK_HELD") == "1":
            return
        import importlib.util
        spec = importlib.util.spec_from_file_location("bot_supervisor", ROOT / "launchers/bot_supervisor.py")
        mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
        spec.loader.exec_module(mod)  # type: ignore[union-attr]
        self._lock = mod.SessionLock(self.session_path)
        if not self._lock.acquire():
            log("❌ Bu oturum başka bir süreçte açık (supervisor, bal_live.sh veya tarama). Çıkılıyor.")
            sys.exit(3)

    async def start(self) -> None:
        self._acquire_session_lock()
        await self.client.connect()
        if not await self.client.is_user_authorized():
            log("❌ Session yetkili değil. Önce: python launchers/bal_launcher.py auth")
            sys.exit(2)
        me: Any = await self.client.get_me()
        log(f"🍯 {self.name} bağlandı: @{getattr(me, 'username', None) or '—'} | GPT: {'açık' if self.openai else 'kapalı'}")

        @self.client.on(events.NewMessage(incoming=True, func=lambda e: e.is_private))
        async def on_dm(event: Any) -> None:
            sender = await event.get_sender()
            if sender is None or getattr(sender, "bot", False):
                return
            uid, text = sender.id, (event.raw_text or "").strip()
            if not text:
                return
            log(f"💬 {getattr(sender, 'first_name', '?')} ({uid}): {text[:120]}")
            if text.lower() in ("/start", "/menu", "menu") and self.menu:
                await event.reply(self.menu)
                return
            if time.time() - self.last_reply.get(uid, 0) < MIN_REPLY_GAP_SEC or not self._rate_ok():
                log("⏳ Hız limiti — bu mesaj atlandı.")
                return
            async with self.client.action(event.chat_id, "typing"):
                reply = await self._answer(uid, text, getattr(sender, "first_name", "") or "")
                await asyncio.sleep(min(1 + len(reply) / 25, 6))
            await event.reply(reply)
            self.last_reply[uid] = time.time()
            self.sent_times.append(time.time())
            log(f"📤 → {uid}: {reply[:120]}")

        log("🔥 Bal hazır, DM'leri dinliyor.")
        loop_task = asyncio.create_task(self.group_loop())
        try:
            await cast(Any, self.client).run_until_disconnected()
        finally:
            loop_task.cancel()

    # ---------- grup mesajları ----------
    @staticmethod
    def _in_range(h: int, rng: List[int]) -> bool:
        if len(rng) != 2:
            return False
        start, end = rng
        return start <= h < end if start < end else (h >= start or h < end)

    def _is_quiet(self) -> bool:
        return self._in_range(time.localtime().tm_hour, self.quiet)

    def _current_pool(self) -> List[str]:
        """Genel mesajlar + şu anki saat dilimine ait mesajlar (sabah/akşam/gece)."""
        h = time.localtime().tm_hour
        pool = list(self.engaging)
        for slot, rng in self.time_slots.items():
            if self._in_range(h, rng):
                pool += self.engaging_by_time.get(slot, [])
        return pool

    def _pick_message(self) -> str:
        all_msgs = self._current_pool()
        pool = [m for m in all_msgs if m not in self.recent_msgs] or all_msgs
        msg = random.choice(pool)
        self.recent_msgs.append(msg)
        return msg

    async def group_loop(self) -> None:
        if not self.spam_on:
            log("ℹ️ Grup mesajları kapalı (autospam / group_spam_enabled).")
            return
        if not self.spam_groups or not (self.engaging or self.engaging_by_time):
            log("ℹ️ spam_groups boş — grup mesajı gönderilmeyecek. 'groups' komutuyla listeyi alıp bal.json'a ekleyin.")
            return
        targets: List[Any] = []
        for g in self.spam_groups:
            try:
                targets.append(await self.client.get_entity(g))
            except Exception as e:
                log(f"⚠️ Grup bulunamadı, atlanıyor: {g} ({e})")
        log(f"📣 Grup döngüsü: {len(targets)} grup, {self.spam_min}-{self.spam_max} sn aralık.")
        await asyncio.sleep(random.randint(30, 90))  # açılışta hemen yazmasın
        while targets:
            if self._is_quiet():
                await asyncio.sleep(600)
                continue
            msg = self._pick_message()
            for ent in list(targets):
                title = getattr(ent, "title", str(getattr(ent, "id", "?")))
                try:
                    await self.client.send_message(ent, msg)
                    log(f"📣 [{title}] {msg}")
                except FloodWaitError as e:
                    log(f"⏳ FloodWait {e.seconds} sn — bekleniyor.")
                    await asyncio.sleep(e.seconds + 5)
                except SlowModeWaitError as e:
                    log(f"🐢 [{title}] yavaş mod, {e.seconds} sn sonra tekrar.")
                except (ChatWriteForbiddenError, UserBannedInChannelError, ChannelPrivateError) as e:
                    log(f"🚫 [{title}] yazma izni yok, listeden çıkarıldı: {type(e).__name__}")
                    targets.remove(ent)
                except Exception as e:
                    log(f"⚠️ [{title}] gönderilemedi: {e}")
                await asyncio.sleep(random.uniform(8, 20))  # gruplar arası bekleme
            await asyncio.sleep(random.randint(self.spam_min, self.spam_max))
        log("ℹ️ Yazılabilecek grup kalmadı, grup döngüsü durdu.")

    async def groups(self) -> None:
        await self.client.connect()
        if not await self.client.is_user_authorized():
            log("❌ Session yetkili değil. Önce 'auth' çalıştırın.")
            sys.exit(2)
        print(f"{'ID':>16}  {'KULLANICI ADI':<24} BAŞLIK")
        async for dlg in self.client.iter_dialogs():
            if dlg.is_group:
                uname = getattr(dlg.entity, "username", None)
                print(f"{dlg.id:>16}  {('@' + uname) if uname else '-':<24} {dlg.name}")
        print('\nbal.json içindeki "spam_groups" listesine @kullaniciadi ya da ID (sayı olarak) ekleyin.')
        await self.client.disconnect()

    async def check(self) -> None:
        await self.client.connect()
        ok = await self.client.is_user_authorized()
        log("✅ Session geçerli." if ok else "❌ Session yok / geçersiz — 'auth' çalıştırın.")
        await self.client.disconnect()
        sys.exit(0 if ok else 1)


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("--") else "start"
    bot = BalBot(parse_slug(sys.argv))
    if cmd not in ("auth", "start", "check", "groups"):
        print(__doc__)
        sys.exit(1)
    asyncio.run(getattr(bot, cmd)())


if __name__ == "__main__":
    main()
