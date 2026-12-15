from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
from typing import Union


def _required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"{name} eksik. README kurulum adimlarini izle.")
    return value


def _chat_reference(raw: str) -> Union[str, int]:
    value = raw.strip()
    if value.lstrip("-").isdigit():
        return int(value)
    if value.lower() == "me":
        return "me"
    return value.removeprefix("@")


@dataclass(frozen=True)
class Settings:
    telegram_api_id: int
    telegram_api_hash: str
    telegram_phone: str
    expected_username: str
    allowed_chat: Union[str, int]
    session_path: Path
    mode: str
    trigger: str
    openai_api_key: str
    openai_model: str

    @classmethod
    def from_env(cls) -> "Settings":
        try:
            api_id = int(_required("TELEGRAM_API_ID"))
        except ValueError as error:
            raise RuntimeError("TELEGRAM_API_ID sayi olmali.") from error

        mode = os.getenv("LALE_MODE", "manual").strip().lower()
        if mode not in {"manual", "auto"}:
            raise RuntimeError("LALE_MODE yalnizca manual veya auto olabilir.")
        if mode == "auto" and os.getenv("LALE_AUTO_MODE_CONFIRM") != "I_UNDERSTAND":
            raise RuntimeError(
                "Auto mod icin LALE_AUTO_MODE_CONFIRM=I_UNDERSTAND ayarlanmalidir."
            )

        session_path = Path(
            os.getenv("TELEGRAM_SESSION_PATH", ".sessions/lale_siyahkare")
        ).expanduser().resolve()
        session_path.parent.mkdir(parents=True, exist_ok=True)

        return cls(
            telegram_api_id=api_id,
            telegram_api_hash=_required("TELEGRAM_API_HASH"),
            telegram_phone=_required("TELEGRAM_PHONE"),
            expected_username=os.getenv("TELEGRAM_EXPECTED_USERNAME", "").strip().lstrip("@"),
            allowed_chat=_chat_reference(os.getenv("TELEGRAM_ALLOWED_CHAT", "me")),
            session_path=session_path,
            mode=mode,
            trigger=os.getenv("LALE_TRIGGER", "!lale").strip() or "!lale",
            openai_api_key=_required("OPENAI_API_KEY"),
            openai_model=os.getenv("OPENAI_MODEL", "gpt-5.4-mini").strip(),
        )
