"""Low-volume announcements for explicitly administrator-approved groups."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import random
import time
from typing import Any, AsyncIterable, Dict, List, Optional, Set, cast

import structlog
from telethon.errors import (
    ChatAdminRequiredError,
    ChatWriteForbiddenError,
    FloodWaitError,
    SlowModeWaitError,
    UserBannedInChannelError,
)

from .groups import parse_group_ids
from .panel_state import read_group_catalog, read_panel_settings, save_group_catalog


logger = structlog.get_logger("gavatcore.approved_announcements")


DEFAULT_TEXT = "İnkâr etmekte özgürsün. Fakat sesindeki tereddüt, senden daha dürüst. Bayanlar DM"
PERSONA_PATH = Path(__file__).resolve().parents[3] / "data/personas/baron.json"

# Baron — 30 Özel Replik (Gruplarda döngüsel/rastgele gönderim için)
DEFAULT_VARIATIONS = [
    "İnkâr etmekte özgürsün. Fakat sesindeki tereddüt, senden daha dürüst. Bayanlar DM",
    "Sana ne istediğini sormayacağım. Önce neyi istemediğini söylemeye çalışırken seni izleyeceğim. Bayanlar DM",
    "Bakışlarını kaçırman beni rahatsız etmiyor. Aksine, doğru yere dokunduğumu gösteriyor. Bayanlar DM",
    "Kendini kontrol ettiğine inanıyorsun. Ne kadar sevimli bir yanılgı. Bayanlar DM",
    "Benden izin beklemiyordun belki. Yine de izin verdiğim anda rahatlayacağını ikimiz de biliyoruz. Bayanlar DM",
    "Bu kadar açıklama yapmana gerek yoktu. Suçluluk, gereğinden fazla konuşmayı sever. Bayanlar DM",
    "Seni yargılamıyorum, sevgili dostum. Yalnızca kendine söylediğin yalanları ayıklıyorum. Bayanlar DM",
    "Soruyu anlamadığını sanmıyorum. Yalnızca dürüst cevabın sonuçlarından çekiniyorsun. Bayanlar DM",
    "İtiraz edebilirsin. Fakat bunu yaparken benden onay beklemeyi bırakmalısın. Bayanlar DM",
    "Merakın seni buraya kadar getirdi. Bundan sonrasını cesaretin belirleyecek. Bayanlar DM",
    "Susman da bir cevap. Üstelik verdiğin cevapların en samimisi olabilir. Bayanlar DM",
    "Kıskançlığını gizlemeye çalışma. Sana sandığından çok daha fazla yakışıyor. Bayanlar DM",
    "Ben sınırlarını zorlamıyorum. Yalnızca onları gerçekten senin çizip çizmediğini merak ediyorum. Bayanlar DM",
    "Kararını verdiğini söylüyorsun ama hâlâ bana bakıyorsun. Demek ki karar henüz sana ait değil. Bayanlar DM",
    "Rahatlamanı istemiyorum. Henüz değil. İnsan kendini en çok huzursuzken ele verir. Bayanlar DM",
    "Bana meydan okumak istiyorsan önce sesindeki o küçük ricadan kurtulmalısın. Bayanlar DM",
    "Ne kadar gururlu olduğunla ilgilenmiyorum. Gururundan ne kadar vazgeçebileceğin daha ilginç. Bayanlar DM",
    "Benden korkmuyorsun. Asıl korktuğun, söylediklerimi haklı bulma ihtimalin. Bayanlar DM",
    "Cevabını biliyorum. Yine de onu senden duymak çok daha zarif olacak. Bayanlar DM",
    "Sabırsızlanma. Beklemek, kontrolün kimde olduğunu hatırlamanın en etkili yoludur. Bayanlar DM",
    "Kendini bana açıklamaya çalışıyorsun. Oysa ben seni çoktan anladım. Bayanlar DM",
    "Bunu ilk kez düşündüğünü söyleme. İnsan ilk kez düşündüğü şeyden böyle utanmaz. Bayanlar DM",
    "Sana güven vermemi bekliyorsun. Önce bana ne kadar güvenmek istediğini itiraf et. Bayanlar DM",
    "Cesaret, korkmamak değildir. Korkuna rağmen doğru cevabı verebilmektir. Bayanlar DM",
    "Şu anda geri çekilebilirsin. Fakat ikimiz de bunun aklını daha fazla kurcalayacağını biliyoruz. Bayanlar DM",
    "Benim sözlerim seni değiştirmiyor. Yalnızca içinde zaten bulunan şeyi görünür kılıyor. Bayanlar DM",
    "Benden ne beklediğini açıkça söyle. Dolambaçlı cevaplar, arzularını daha masum göstermiyor. Bayanlar DM",
    "Kendini savunmaya devam et. Her cümlenle bana biraz daha fazlasını anlatıyorsun. Bayanlar DM",
    "Beni etkilemeye çalışma. Dürüst olman, gösterebileceğin bütün cesaretten daha etkileyici. Bayanlar DM",
    "Kapı hâlâ açık, sevgili dostum. İlginç olan, senin neden hâlâ içeride olduğun. Bayanlar DM",
]


class ApprovedAnnouncementService:
    """Send safe, periodic announcements to approved Arayış groups without spamming."""

    def __init__(self, client: Any) -> None:
        self.client = client
        self.enabled = os.getenv("ANNOUNCEMENT_ENABLED", "false").lower() == "true"
        self.text = os.getenv("ANNOUNCEMENT_TEXT", DEFAULT_TEXT).strip()
        self.use_variations = (
            os.getenv("ANNOUNCEMENT_VARIATIONS", "true").lower() == "true"
        )
        raw_approved = os.getenv("ANNOUNCEMENT_APPROVED_GROUP_IDS", "").strip()
        discovered = parse_group_ids(os.getenv("ARAYIS_SOURCE_GROUP_IDS", ""))
        discovered_set = set(discovered)

        # "all" veya "auto" verilirse veya ANNOUNCEMENT_TARGET_ALL_ARAYIS=true ise tüm keşfedilen gruplar hedeflenir
        broad_targeting = (
            raw_approved.lower() in ("all", "auto", "*")
            or os.getenv("ANNOUNCEMENT_TARGET_ALL_ARAYIS", "false").lower() == "true"
        )
        # A larger promotional pool requires an explicit, administrator-approved ID list.
        self.variations = (
            list(DEFAULT_VARIATIONS) if broad_targeting else self._load_variations()
        )
        self._message_queue: List[str] = []
        self._last_message: Optional[str] = None
        if broad_targeting:
            logger.warning("Geniş hedeflemede yeni Baron mesaj havuzu devre dışı")

        if broad_targeting:
            self.approved_ids = list(discovered)
        else:
            self.approved_ids = parse_group_ids(raw_approved)

        self.target_ids = [
            group_id for group_id in self.approved_ids if group_id in discovered_set
        ]
        self.rejected_ids = [
            group_id for group_id in self.approved_ids if group_id not in discovered_set
        ]

        # Agresif ve eşzamanlı gönderim ayarları
        self.concurrency = max(
            1, min(10, int(os.getenv("ANNOUNCEMENT_CONCURRENCY", "3")))
        )
        self.interval_seconds = max(
            360, int(os.getenv("ANNOUNCEMENT_INTERVAL_SECONDS", "480"))
        )
        self.gap_seconds = max(
            60, int(os.getenv("ANNOUNCEMENT_GROUP_GAP_SECONDS", "360"))
        )
        self.max_groups = max(
            1, int(os.getenv("ANNOUNCEMENT_MAX_GROUPS", "100"))
        )
        self.state_path = Path(
            os.getenv("ANNOUNCEMENT_STATE_PATH", "data/runtime/announcement_state.json")
        )
        self.last_sent = self._load_state()
        self.group_names: Dict[int, str] = {}
        self._flood_wait_until: Optional[datetime] = None
        self._task: Optional[asyncio.Task] = None
        self._stopped = asyncio.Event()
        self._panel_managed = False

    def _apply_panel_settings(self) -> None:
        settings = read_panel_settings()
        if settings is None or "announcements_enabled" not in settings:
            return
        self._panel_managed = True
        self.enabled = bool(settings.get("announcements_enabled", False))
        self.interval_seconds = max(360, int(settings.get("interval_seconds", 480)))
        selected = {int(value) for value in settings.get("group_ids", [])}
        catalog = read_group_catalog()
        self.target_ids = [
            int(group["id"]) for group in catalog
            if group.get("id") is not None
            and int(group["id"]) in selected
            and group.get("can_send_messages", False)
        ][:self.max_groups]
        if self.variations is DEFAULT_VARIATIONS or len(self.variations) == len(DEFAULT_VARIATIONS):
            self.variations = self._load_variations()
            self._message_queue.clear()

    async def _build_group_cache(self) -> None:
        """Kanal/grup isimlerini ve kullanıcı adlarını önbelleğe al"""
        iter_dialogs = getattr(self.client, "iter_dialogs", None)
        if not callable(iter_dialogs):
            return
        catalog: List[Dict[str, Any]] = []
        try:
            async for dialog in cast(AsyncIterable[Any], iter_dialogs()):
                if getattr(dialog, "is_group", False):
                    entity = getattr(dialog, "entity", None)
                    title = getattr(dialog, "name", None) or getattr(entity, "title", None) or "İsimsiz Grup"
                    username = getattr(entity, "username", None)
                    name_str = f'"{title}"' + (f" (@{username})" if username else "")
                    marked_id = getattr(dialog, "id", None)
                    if marked_id is not None:
                        self.group_names[int(marked_id)] = name_str
                    try:
                        from telethon.utils import get_peer_id
                        peer_id = int(get_peer_id(entity))
                        self.group_names[peer_id] = name_str
                    except Exception:
                        peer_id = int(marked_id) if marked_id is not None else None
                    if peer_id is None:
                        continue
                    banned = getattr(entity, "banned_rights", None)
                    default_banned = getattr(entity, "default_banned_rights", None)
                    is_admin = bool(getattr(entity, "creator", False) or getattr(entity, "admin_rights", None))
                    catalog.append({
                        "id": peer_id,
                        "title": title,
                        "username": username or "",
                        "is_admin": is_admin,
                        "can_send_messages": not bool(
                            getattr(banned, "send_messages", False)
                            or (getattr(default_banned, "send_messages", False) and not is_admin)
                        ),
                    })
            save_group_catalog(catalog)
        except Exception as error:
            logger.warning("Grup başlıkları önbelleğe alınamadı", error=str(error))

    async def get_group_name(self, group_id: int) -> str:
        """Grup başlığını döndürür (önbellek veya sorgu ile)"""
        if group_id in self.group_names:
            return self.group_names[group_id]
        get_entity = getattr(self.client, "get_entity", None)
        if callable(get_entity):
            try:
                entity = await cast(Any, get_entity)(group_id)
                title = getattr(entity, "title", None) or getattr(entity, "name", None) or str(group_id)
                username = getattr(entity, "username", None)
                name_str = f'"{title}"' + (f" (@{username})" if username else "")
                self.group_names[group_id] = name_str
                return name_str
            except Exception:
                pass
        return f"Grup ID: {group_id}"

    @staticmethod
    def _load_variations() -> List[str]:
        """Use the Baron persona as the single source for announcement copy."""
        try:
            persona = json.loads(PERSONA_PATH.read_text(encoding="utf-8"))
            messages = persona.get("engaging_messages", [])
            if isinstance(messages, list):
                cleaned = [message.strip() for message in messages if isinstance(message, str) and message.strip()]
                if cleaned:
                    return list(dict.fromkeys(cleaned))
        except (OSError, ValueError, TypeError) as error:
            logger.warning("Baron mesaj havuzu okunamadı", error=str(error))
        return list(DEFAULT_VARIATIONS)

    def get_message_text(self) -> str:
        """Return a shuffled message without repeating until the pool is exhausted."""
        if not self.use_variations or not self.variations:
            return self.text
        if not self._message_queue:
            self._message_queue = list(self.variations)
            random.shuffle(self._message_queue)
            if len(self._message_queue) > 1 and self._message_queue[-1] == self._last_message:
                self._message_queue[0], self._message_queue[-1] = (
                    self._message_queue[-1], self._message_queue[0]
                )
        message = self._message_queue.pop()
        self._last_message = message
        return message

    def validate(self) -> None:
        if self.rejected_ids:
            raise ValueError(
                "Onay listesindeki bazı gruplar keşfedilmiş ARAYIŞ grupları değil: "
                + ", ".join(str(value) for value in self.rejected_ids)
            )
        if len(self.target_ids) > self.max_groups:
            raise ValueError(
                f"Onaylı grup sayısı güvenlik sınırını aşıyor ({len(self.target_ids)} > {self.max_groups})"
            )
        if self.enabled and not self.target_ids:
            raise ValueError(
                "Duyuru açık ama ANNOUNCEMENT_APPROVED_GROUP_IDS içinde doğrulanmış grup yok"
            )

    def start(self) -> Optional[asyncio.Task]:
        if read_panel_settings() is None and self.enabled:
            self.validate()
        self._task = asyncio.create_task(
            self._run(), name="approved-group-announcements"
        )
        return self._task

    async def stop(self) -> None:
        self._stopped.set()
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass

    async def _run(self) -> None:
        # Başlangıçta grup isimlerini önbelleğe al
        await self._build_group_cache()
        last_catalog_refresh = time.monotonic()

        # Hızlı başlangıç (2-5 saniye)
        initial_jitter = random.randint(2, 5)
        try:
            await asyncio.wait_for(self._stopped.wait(), timeout=initial_jitter)
            return
        except asyncio.TimeoutError:
            pass

        while not self._stopped.is_set():
            if time.monotonic() - last_catalog_refresh >= 900:
                await self._build_group_cache()
                last_catalog_refresh = time.monotonic()
            await self.send_due()
            try:
                # Poll panel settings so disabling a group does not need a bot restart.
                cooldown = 30
                await asyncio.wait_for(self._stopped.wait(), timeout=cooldown)
            except asyncio.TimeoutError:
                continue

    async def send_due(self) -> bool:
        self._apply_panel_settings()
        if not self.enabled:
            return True
        now = datetime.now(timezone.utc)
        target_list = [
            group_id for group_id in self.target_ids
            if not (
                self.last_sent.get(str(group_id))
                and now - self.last_sent[str(group_id)] < timedelta(seconds=self.interval_seconds)
            )
        ]
        if not target_list:
            return True

        # Sıralamayı rastgele karıştır
        random.shuffle(target_list)
        print(
            f"\n🚀 [DUYURU BAŞLADI] {len(target_list)} seçili gruba gönderim başlıyor...",
            flush=True,
        )

        semaphore = asyncio.Semaphore(self.concurrency)

        async def worker(group_id: int) -> None:
            if self._stopped.is_set():
                return
            async with semaphore:
                if self._stopped.is_set():
                    return

                # Aktif FloodWait varsa bekle
                if self._flood_wait_until:
                    remaining = (self._flood_wait_until - datetime.now(timezone.utc)).total_seconds()
                    if remaining > 0:
                        try:
                            await asyncio.wait_for(self._stopped.wait(), timeout=remaining)
                            return
                        except asyncio.TimeoutError:
                            pass

                name = await self.get_group_name(group_id)
                message_text = self.get_message_text()
                self._apply_panel_settings()
                if not self.enabled or group_id not in self.target_ids:
                    return
                try:
                    await self.client.send_message(group_id, message_text)
                    self.last_sent[str(group_id)] = datetime.now(timezone.utc)
                    self._save_state()
                    logger.info(
                        "Arayış grubu duyurusu gönderildi",
                        group_id=group_id,
                        name=name,
                        text=message_text,
                    )
                    print(
                        f"✅ [DUYURU GÖNDERİLDİ] {name} ({group_id}) -> {message_text}",
                        flush=True,
                    )
                except FloodWaitError as error:
                    wait_time = error.seconds + 5
                    self._flood_wait_until = datetime.now(timezone.utc) + timedelta(seconds=wait_time)
                    logger.warning("Telegram FloodWait", seconds=wait_time)
                    print(
                        f"⚠️ [SPAM KORUMASI] {name} FloodWait ({wait_time}s) alındı, geçici duraklatıldı...",
                        flush=True,
                    )
                    try:
                        await asyncio.wait_for(self._stopped.wait(), timeout=wait_time)
                    except asyncio.TimeoutError:
                        pass
                except (
                    ChatWriteForbiddenError,
                    UserBannedInChannelError,
                    ChatAdminRequiredError,
                ) as error:
                    logger.warning("Yazma yetkisi yok, atlandı", group_id=group_id, error=str(error))
                    print(f"⛔ [YETKİ YOK / ATLANDI] {name} ({group_id})", flush=True)
                except SlowModeWaitError as error:
                    print(f"⏳ [SLOW MODE] {name} ({error.seconds}s bekleniyor)...", flush=True)
                    if error.seconds <= 30:
                        await asyncio.sleep(error.seconds + 1)
                        try:
                            await self.client.send_message(group_id, message_text)
                            self.last_sent[str(group_id)] = datetime.now(timezone.utc)
                            self._save_state()
                            print(f"✅ [DUYURU GÖNDERİLDİ] {name} ({group_id}) -> {message_text}", flush=True)
                        except Exception:
                            pass
                except Exception as error:
                    logger.warning("Duyuru gönderilemedi", group_id=group_id, error=str(error))
                    print(f"❌ [HATA] {name}: {error}", flush=True)

                # Gruplar arası hafif jitterlı bekleme (aynı worker yuvası için)
                jitter = random.randint(2, 8)
                gap = self.gap_seconds + jitter
                try:
                    await asyncio.wait_for(self._stopped.wait(), timeout=gap)
                except asyncio.TimeoutError:
                    pass

        tasks = [asyncio.create_task(worker(gid)) for gid in target_list]
        await asyncio.gather(*tasks, return_exceptions=True)
        print(
            "🏁 [DUYURU TURU TAMAMLANDI] Bir sonraki tur 5-7 dakika sonra.\n",
            flush=True,
        )
        return True

    def _load_state(self) -> Dict[str, datetime]:
        if not self.state_path.exists():
            return {}
        try:
            raw = json.loads(self.state_path.read_text(encoding="utf-8"))
            return {
                str(key): datetime.fromisoformat(value)
                for key, value in raw.items()
                if isinstance(value, str)
            }
        except (OSError, ValueError, TypeError) as error:
            logger.warning("Duyuru durumu okunamadı", error=str(error))
            return {}

    def _save_state(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        serializable = {
            key: value.isoformat() for key, value in self.last_sent.items()
        }
        temporary = self.state_path.with_suffix(self.state_path.suffix + ".tmp")
        temporary.write_text(
            json.dumps(serializable, ensure_ascii=False, indent=2, sort_keys=True)
            + "\n",
            encoding="utf-8",
        )
        os.chmod(temporary, 0o600)
        os.replace(temporary, self.state_path)
