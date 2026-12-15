"""Local hybrid session and opt-in creator application pilot; no Telegram transport."""
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
import re
import sqlite3
import unicodedata
from contextlib import closing
from time import time
from uuid import UUID, uuid4

from handlers.customer_crm import Card, PrivateCRM, eligible
from handlers.gawatbaba_pilot import (
    MAX_INPUT_CHARS, Admission, GawatBabaPilot, Mode, Outcome, Result, Route, Verdict,
)

NOTICE = (
    "Burası GawatBaba. Sohbette otomatik yanıt kullanılabilir; yetkili ekip görüşmeyi "
    "inceleyebilir ve gerektiğinde devralabilir. Ekiple görüşmek için /ekip yaz."
)
IDENTITY = (
    "Burası GawatBaba. Bu yanıtta otomasyon kullanılıyor. Yetkili ekip gerektiğinde "
    "devralabilir; kişisel operatör bilgileri paylaşılmaz."
)
PENDING = "Talebin ekibe iletilmek üzere sıraya alındı. Henüz bir ekip üyesi bağlanmadı."
ACTIVE = "Bu görüşmeyi yetkili ekip devraldı. Otomatik yanıtlar şu anda duraklatıldı."
CREATOR_INFO = (
    "Sahne ve içerik ekibimize katılmak isteyen 18+ üreticiler kendi istekleriyle "
    "başvurabilir. Şartları ekip açıklar; otomatik kabul, gelir garantisi veya "
    "başvuru ücreti yoktur. İstediğin zaman vazgeçebilirsin."
)
HYBRID_PERSONA = (
    "Sen GawatBaba, Seferverse'ün kurmaca sahne ekibinin abisi ve menajerisin. "
    "Kısa, doğal ve saygılı Türkçe konuş. Pazarlığı önerirsin, son kararı üretici verir. "
    "Sohbetin otomatik destekli olduğunu inkâr etme; bunu her yanıtta tekrarlama. "
    "Sorulursa otomatik destek ve gerektiğinde yetkili ekibin devrini açıkla; "
    "operatörün adını, hesabını veya o anda izlediğine dair bilgi verme. "
    "Söylentiyi teyitli durumla karıştırma; sonraki mesajda da belirsizliği koru. "
    "Fiyat, sözleşme, randevu, ekip erişilebilirliği ve işe kabul uydurma. "
    "Başvuru sadece 18+ ve gönüllü; karar insanda, ayrılma serbest."
)

_DISCLOSURE = re.compile(
    r"\b(?:bot musun|bot mu|robot musun|otomatik mi|yapay zek[aâ] m[ıi]|"
    r"operatör(?:ün)? kim|kim yazıyor|gerçek insan m[ıi]|insan mısın|beni kim izliyor)\b", re.I,
)


class Role(str, Enum):
    HOST = "sunucu"
    CREATOR = "icerik_ureticisi"
    EDITOR = "editor"


class Feedback(str, Enum):
    DISCLOSURE = "disclosure"
    CONTINUITY = "continuity"
    CANON = "canon"
    BOUNDARIES = "boundaries"
    APPLICATION = "application"


class Correction(str, Enum):
    RUMOR = "rumor"
    DRAFT = "draft"
    PRICE = "price"
    CONSENT = "consent"


# Curated intent matches only. No Telegram text, handles or PII land in SQLite.
_CORRECTIONS = {
    Correction.RUMOR: (
        {"baron lara'nın babası mı", "lara ile baron akraba mı"},
        "O laf söylenti. Doğrulanmadan aile bağı varmış gibi konuşmayız.",
    ),
    Correction.DRAFT: (
        {"prova tarihi kesinleşti mi", "taslak tarihi duyuralım mı"},
        "Taslak başka, teyit başka. Ekip onay vermeden kesin tarih diye duyurmayız.",
    ),
    Correction.PRICE: (
        {"kesin fiyat ne", "şimdi ödeme yapayım mı"},
        "Şu anda teyitli bir fiyat yok. Ekip yazılı olarak netleştirmeden para gönderme.",
    ),
    Correction.CONSENT: (
        {"oyuncu istemezse teklif kapanır mı", "başvurumu geri çekebilir miyim"},
        "Son karar üreticinin. İstemiyorsan süreç durur; başvurunu geri çekebilirsin.",
    ),
}


def _normalized(text: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", text).casefold()
                    .replace("\u0307", "").replace("’", "'").split())


@dataclass(frozen=True)
class Eligibility:
    """Construct only from authenticated server checks, never from message text."""
    adult_verified: bool
    opted_in: bool


@dataclass(frozen=True)
class Operator:
    """Internal authorization assertion, never construct from Telegram payload."""
    authorized: bool
    ref: UUID


_SCHEMA = """
CREATE TABLE IF NOT EXISTS hybrid_sessions (
    ref TEXT PRIMARY KEY,
    state TEXT NOT NULL CHECK(state IN ('bot', 'pending', 'human')),
    operator TEXT,
    epoch INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS creator_applications (
    ref TEXT PRIMARY KEY,
    session TEXT NOT NULL UNIQUE,
    role TEXT NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('in_review','needs_interview','not_selected','withdrawn')),
    updated INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS approved_corrections (
    topic TEXT PRIMARY KEY, enabled INTEGER NOT NULL CHECK(enabled IN (0,1))
);
CREATE TABLE IF NOT EXISTS aggregate_feedback (
    day INTEGER NOT NULL, category TEXT NOT NULL, count INTEGER NOT NULL,
    PRIMARY KEY(day, category)
);
"""


def _id(value: UUID) -> str:
    if not isinstance(value, UUID) or value.version != 4:
        raise ValueError("use a random UUID, not a phone, username, or chat ID")
    return value.hex


class HybridStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        if not self.path.parent.is_dir():
            raise ValueError("create a private storage directory first")
        self.path.touch(mode=0o600, exist_ok=True)
        if self.path.stat().st_mode & 0o077:
            raise ValueError("operator database must not be shared")
        with closing(self._open()) as db, db:
            db.executescript(_SCHEMA)

    def _open(self):
        return sqlite3.connect(self.path, timeout=5)

    def snapshot(self, session: UUID):
        with closing(self._open()) as db:
            return db.execute("SELECT state, epoch FROM hybrid_sessions WHERE ref=?",
                              (_id(session),)).fetchone()

    def start(self, session: UUID) -> None:
        with closing(self._open()) as db, db:
            db.execute("INSERT OR IGNORE INTO hybrid_sessions(ref,state) VALUES (?,'bot')", (_id(session),))

    def request_handoff(self, session: UUID) -> None:
        with closing(self._open()) as db, db:
            db.execute("UPDATE hybrid_sessions SET state='pending',epoch=epoch+1 "
                       "WHERE ref=? AND state='bot'", (_id(session),))

    def set_handoff(self, session: UUID, operator: Operator, *, take: bool) -> bool:
        if not isinstance(operator, Operator) or operator.authorized is not True:
            return False
        ref = _id(operator.ref)
        with closing(self._open()) as db, db:
            if take:
                result = db.execute("UPDATE hybrid_sessions SET state='human',operator=?,epoch=epoch+1 "
                                    "WHERE ref=? AND state='pending'", (ref, _id(session)))
            else:
                result = db.execute("UPDATE hybrid_sessions SET state='bot',operator=NULL,epoch=epoch+1 "
                                    "WHERE ref=? AND state='human' AND operator=?", (_id(session), ref))
            return result.rowcount == 1

    def apply(self, session: UUID, role: Role, eligibility: Eligibility) -> UUID | None:
        if (not isinstance(eligibility, Eligibility) or eligibility.adult_verified is not True
                or eligibility.opted_in is not True or not isinstance(role, Role)):
            return None
        with closing(self._open()) as db, db:
            sid = _id(session)
            if db.execute("SELECT 1 FROM hybrid_sessions WHERE ref=?", (sid,)).fetchone() is None:
                return None
            new = uuid4()
            db.execute("INSERT OR IGNORE INTO creator_applications VALUES (?,?,?,'in_review',?)",
                       (new.hex, sid, role.value, int(time())))
            ref, state = db.execute("SELECT ref,state FROM creator_applications WHERE session=?",
                                    (sid,)).fetchone()
            return None if state == "withdrawn" else UUID(ref)

    def applications_for_review(self, operator: Operator) -> list[tuple[str, str]]:
        if not isinstance(operator, Operator) or operator.authorized is not True:
            return []
        with closing(self._open()) as db:
            return db.execute("SELECT ref,role FROM creator_applications WHERE state='in_review' "
                              "ORDER BY updated,ref LIMIT 50").fetchall()

    def application_status(self, session: UUID) -> str | None:
        with closing(self._open()) as db:
            row = db.execute("SELECT state FROM creator_applications WHERE session=?",
                             (_id(session),)).fetchone()
        return row[0] if row else None

    def review_application(self, application: UUID, operator: Operator, *, interview: bool) -> bool:
        if not isinstance(operator, Operator) or operator.authorized is not True:
            return False
        if type(interview) is not bool:
            return False
        state = "needs_interview" if interview else "not_selected"
        with closing(self._open()) as db, db:
            result = db.execute("UPDATE creator_applications SET state=?,updated=? "
                                "WHERE ref=? AND state='in_review'", (state, int(time()), _id(application)))
            return result.rowcount == 1

    def withdraw(self, session: UUID) -> bool:
        with closing(self._open()) as db, db:
            result = db.execute("UPDATE creator_applications SET state='withdrawn',updated=? "
                                "WHERE session=? AND state!='withdrawn'", (int(time()), _id(session)))
            return result.rowcount == 1

    def set_correction(self, topic: Correction, operator: Operator, *, enabled: bool) -> bool:
        if (not isinstance(operator, Operator) or operator.authorized is not True
                or not isinstance(topic, Correction) or type(enabled) is not bool):
            return False
        with closing(self._open()) as db, db:
            db.execute("INSERT INTO approved_corrections VALUES (?,?) "
                       "ON CONFLICT(topic) DO UPDATE SET enabled=excluded.enabled", (topic.value, int(enabled)))
        return True

    def correction_reply(self, text: str) -> str | None:
        text = _normalized(text).rstrip("?.! ")
        for topic, (matches, answer) in _CORRECTIONS.items():
            if text not in matches:
                continue
            with closing(self._open()) as db:
                row = db.execute("SELECT enabled FROM approved_corrections WHERE topic=?",
                                 (topic.value,)).fetchone()
            return answer if row == (1,) else None
        return None

    def count_feedback(self, category: Feedback) -> None:
        """Record a trusted, enumerated finding, never a customer dialogue."""
        if not isinstance(category, Feedback):
            raise ValueError("feedback requires a predefined category")
        with closing(self._open()) as db, db:
            db.execute("INSERT INTO aggregate_feedback VALUES (?,?,1) "
                       "ON CONFLICT(day,category) DO UPDATE SET count=count+1",
                       (int(time()) // 86400, category.value))

    def priorities(self, days: int = 7) -> list[tuple[str, int]]:
        if type(days) is not int or not 1 <= days <= 30:
            raise ValueError("window must be 1–30 days")
        today = int(time()) // 86400
        with closing(self._open()) as db:
            return db.execute("SELECT category,SUM(count) AS n FROM aggregate_feedback "
                              "WHERE day BETWEEN ? AND ? GROUP BY category ORDER BY n DESC,category",
                              (today - days + 1, today)).fetchall()

    def prune(self) -> None:
        """Keep minimal application and feedback state for at most 30 days when called."""
        now = int(time())
        with closing(self._open()) as db, db:
            db.execute("DELETE FROM creator_applications WHERE updated < ?", (now - 30 * 86400,))
            db.execute("DELETE FROM aggregate_feedback WHERE day < ?", (now // 86400 - 29,))


class HybridPilot:
    def __init__(self, store: HybridStore, *, crm: PrivateCRM | None = None, **router_options):
        self.store = store
        self.crm = crm
        self.router = GawatBabaPilot(persona=HYBRID_PERSONA, **router_options)

    def operator_card(self, session: UUID, customer: UUID, operator: Operator) -> Card | None:
        # The host must bind these opaque IDs to each other, not accept client identifiers.
        if not self.crm or not isinstance(operator, Operator) or operator.authorized is not True:
            return None
        with closing(self.store._open()) as db:
            assignment = db.execute("SELECT operator FROM hybrid_sessions WHERE ref=? AND state='human'",
                                    (_id(session),)).fetchone()
        if assignment != (_id(operator.ref),) or not self.crm.store.bound(session, customer):
            return None
        generation, card = self.crm.store.snapshot(customer)
        # Operator gets topics only, not model inputs or an unrestricted transcript.
        return Card(card.open_topics, card.recently_closed_topics, ()) if generation else None

    async def reply(self, session: UUID, text: str, admission: Admission, *,
                    customer: UUID | None = None) -> Result:
        if (not isinstance(text, str) or len(text) > MAX_INPUT_CHARS or not text.strip()
                or not isinstance(admission, Admission)):
            return Result(Outcome.BLOCKED)
        normalized = _normalized(text)
        if (self.crm and customer is not None and
                (admission.mode is Mode.PRIVATE or normalized == "/unut") and
                not self.crm.store.bind(session, customer)):
            return Result(Outcome.BLOCKED)
        current = self.store.snapshot(session)
        if current is None:
            self.store.start(session)
            # Do not send user's first message to a provider before the notice.
            return Result(Outcome.OK, Route.STATIC, NOTICE)
        state, _ = current
        if normalized == "/ekip":
            self.store.request_handoff(session)
            state, _ = self.store.snapshot(session)
            return Result(Outcome.OK, Route.STATIC, ACTIVE if state == "human" else PENDING)
        if normalized == "/start":
            return Result(Outcome.OK, Route.STATIC, NOTICE)
        if self.crm and customer is not None and normalized in {"/hatirla", "/unut"}:
            # Forget remains available even if access to private replies was withdrawn.
            if normalized == "/hatirla" and not eligible(admission):
                return Result(Outcome.BLOCKED)
            remember = normalized == "/hatirla"
            self.crm.store.set_memory(customer, remember)
            return Result(Outcome.OK, Route.STATIC, (
                "Geçmişi hatırlama açıldı. Son mesajlar 14 gün, konuşulan konular 30 gün "
                "yerel olarak kalır. Kapatmak ve geçmişi silmek için /unut yaz."
                if remember else "Yerel sohbet geçmişin ve konu kartın silindi."
            ))
        if state == "human":
            return Result(Outcome.BLOCKED)
        if state == "pending":
            return Result(Outcome.OK, Route.STATIC, PENDING)
        if _DISCLOSURE.search(normalized) or normalized == "/hakkinda":
            return Result(Outcome.OK, Route.STATIC, IDENTITY)
        if normalized == "/basvuru":
            return Result(Outcome.OK, Route.STATIC, CREATOR_INFO)
        if admission.mode is Mode.NORMAL and admission.verdict is Verdict.NORMAL_OK:
            correction = self.store.correction_reply(text)
            if correction is not None:
                if self.store.snapshot(session) != current:
                    return Result(Outcome.BLOCKED)
                return Result(Outcome.OK, Route.STATIC, correction)
        if self.crm is not None and admission.mode is Mode.PRIVATE:
            if customer is None:
                return Result(Outcome.BLOCKED)
            result = await self.crm.reply(
                customer, text, admission, HYBRID_PERSONA,
                still_active=lambda: self.store.snapshot(session) == current,
            )
            if result.outcome is Outcome.HANDOFF and self.store.snapshot(session) == current:
                self.store.request_handoff(session)
                return Result(Outcome.OK, Route.STATIC, PENDING)
        else:
            result = await self.router.reply(text, admission)
        # If a person requested a handoff while this reply was generated, discard it.
        if self.store.snapshot(session) != current:
            return Result(Outcome.BLOCKED)
        return result
