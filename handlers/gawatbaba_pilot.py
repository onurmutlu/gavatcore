"""Offline pilot. No Telegram imports, network clients, or external fallback."""

import asyncio
from dataclasses import dataclass
from enum import Enum, auto
from threading import Lock
from typing import Awaitable, Callable

PERSONA = (
    "Sen GawatBaba, Seferverse'ün kurmaca sahne ekibinin abisi ve menajerisin. "
    "Sokak ağzın kısa ve doğal; zor anda koruyucusun. "
    "Pazarlığı sen yaparsın, son sözü şovcu söyler. "
    "Doğrulanmamış aile dedikodularını gerçek diye anlatma. "
    "Bir yapay zekâ karakteri olduğunu gizleme."
)
MAX_INPUT_CHARS = 1200
MAX_OUTPUT_TOKENS = 120
MAX_REPLY_CHARS = 800

_STATIC = {
    "/menu": "Sohbet için mesajını yaz. Menüde henüz satışa açık ürün yok.",
    "/fiyat": "Pilot devam ediyor, henüz fiyat açıklanmadı.",
}


class Mode(Enum):
    NORMAL = auto()
    PRIVATE = auto()


class Verdict(Enum):
    NORMAL_OK = auto()
    PRIVATE_OK = auto()
    BLOCK = auto()


class Route(Enum):
    STATIC = auto()
    REVIEWED = auto()
    EXTERNAL = auto()
    LOCAL = auto()


class Outcome(Enum):
    OK = auto()
    BLOCKED = auto()
    LIMIT_REACHED = auto()
    UNAVAILABLE = auto()


@dataclass(frozen=True)
class Admission:
    """Server-side decision, never deserialize from Telegram or model output."""

    mode: Mode
    verdict: Verdict
    age_verified: bool = False
    opted_in: bool = False


@dataclass(frozen=True)
class Result:
    outcome: Outcome
    route: Route | None = None
    text: str | None = None


Model = Callable[[str, str, int], Awaitable[str]]
Review = Callable[[str, Admission], Verdict]


class RequestBudget:
    """Thread-safe per-process count, not a provider billing limit."""

    def __init__(self, calls: int):
        if type(calls) is not int or calls < 0:
            raise ValueError("calls must be a non-negative integer")
        self._remaining = calls
        self._lock = Lock()

    def reserve(self) -> bool:
        with self._lock:
            if self._remaining == 0:
                return False
            self._remaining -= 1
            return True


class GawatBabaPilot:
    def __init__(
        self,
        *,
        review: Review,
        external: Model | None,
        local: Model | None,
        budget: RequestBudget,
        timeout_seconds: float = 10,
        reviewed_lookup: Callable[[str], str | None] | None = None,
    ):
        if not 0 < timeout_seconds <= 30:
            raise ValueError("timeout must be greater than 0 and at most 30 seconds")
        self._reviewed_lookup = reviewed_lookup
        self._review = review
        self._external = external
        self._local = local
        self._budget = budget
        self._timeout = timeout_seconds

    async def reply(self, text: str, admission: Admission) -> Result:
        if not isinstance(text, str) or len(text) > MAX_INPUT_CHARS:
            return Result(Outcome.BLOCKED)
        text = text.strip()
        if not text or not isinstance(admission, Admission):
            return Result(Outcome.BLOCKED)
        if admission.mode is Mode.PRIVATE:
            if (
                admission.verdict is not Verdict.PRIVATE_OK
                or admission.age_verified is not True
                or admission.opted_in is not True
            ):
                return Result(Outcome.BLOCKED)
            model, route, expected = self._local, Route.LOCAL, Verdict.PRIVATE_OK
        elif admission.mode is Mode.NORMAL and admission.verdict is Verdict.NORMAL_OK:
            if text in _STATIC:
                return Result(Outcome.OK, Route.STATIC, _STATIC[text])
            model, route, expected = self._external, Route.EXTERNAL, Verdict.NORMAL_OK
        else:
            return Result(Outcome.BLOCKED)

        if text.startswith("/"):
            # Unknown commands can contain codes or other private arguments.
            return Result(Outcome.BLOCKED)

        # Recheck the exact message locally before any provider receives it.
        try:
            verdict = self._review(text, admission)
        except Exception:
            return Result(Outcome.BLOCKED)
        if verdict is not expected:
            return Result(Outcome.BLOCKED)
        if admission.mode is Mode.NORMAL and self._reviewed_lookup is not None:
            try:
                saved = self._reviewed_lookup(text)
                if saved is not None:
                    if (not isinstance(saved, str) or not saved.strip()
                            or len(saved) > MAX_REPLY_CHARS
                            or self._review(saved, admission) is not expected):
                        return Result(Outcome.BLOCKED)
                    return Result(Outcome.OK, Route.REVIEWED, saved.strip())
            except Exception:
                # An unavailable store must not leak the message to a provider.
                return Result(Outcome.UNAVAILABLE, Route.REVIEWED)
        if model is None:
            return Result(Outcome.UNAVAILABLE, route)
        if not self._budget.reserve():
            return Result(Outcome.LIMIT_REACHED, route)
        try:
            reply = await asyncio.wait_for(
                model(PERSONA, text, MAX_OUTPUT_TOKENS), timeout=self._timeout
            )
        except Exception:
            # No provider retry or payload logging. An attempted call stays charged
            # to the pilot quota because upstream may already have billed it.
            return Result(Outcome.UNAVAILABLE, route)
        if not isinstance(reply, str) or not reply.strip() or len(reply) > MAX_REPLY_CHARS:
            return Result(Outcome.UNAVAILABLE, route)
        return Result(Outcome.OK, route, reply.strip())
