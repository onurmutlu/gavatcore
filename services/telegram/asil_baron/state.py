"""Persistent local preferences for the inbound DM assistant."""

from __future__ import annotations

import json
import os
from pathlib import Path
import tempfile
from typing import Dict

import structlog


logger = structlog.get_logger("gavatcore.asil_baron_state")


class ChatPreferenceStore:
    """Persist consent choices without storing conversation content."""

    def __init__(self, path: Path):
        self.path = path
        self._values: Dict[str, str] = {}
        self._load()

    def _load(self) -> None:
        if not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                self._values = {
                    str(key): str(value)
                    for key, value in raw.items()
                    if value in {"enabled", "disabled", "prompted"}
                }
        except (OSError, ValueError) as error:
            logger.warning(
                "DM tercih dosyası okunamadı; boş durumla devam ediliyor", error=str(error)
            )

    def get(self, chat_id: int) -> str:
        return self._values.get(str(chat_id), "unknown")

    def set(self, chat_id: int, value: str) -> None:
        if value not in {"enabled", "disabled", "prompted"}:
            raise ValueError(f"Geçersiz sohbet tercihi: {value}")
        self._values[str(chat_id)] = value
        self._save()

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temp_name = tempfile.mkstemp(
            prefix=f".{self.path.name}.", dir=str(self.path.parent), text=True
        )
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(self._values, handle, ensure_ascii=False, indent=2, sort_keys=True)
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(temp_name, 0o600)
            os.replace(temp_name, self.path)
        finally:
            if os.path.exists(temp_name):
                os.unlink(temp_name)
