"""Versioned, atomic management of Baron's ready-to-publish message bank."""

import hashlib
import json
import os
import stat
import tempfile
from pathlib import Path
from typing import Any, Dict, List


class MessageBankConflict(Exception):
    """The underlying JSON changed since the editor loaded it."""


def _read(path: Path) -> tuple:
    raw = path.read_bytes()
    document = json.loads(raw)
    if not isinstance(document, dict):
        raise ValueError("Hazır mesaj JSON yapısı geçersiz")
    messages = document.get("engaging_messages")
    if messages is None:
        messages = []
        document["engaging_messages"] = messages
    if not isinstance(messages, list):
        raise ValueError("Hazır mesaj JSON yapısı geçersiz")
    if not all(isinstance(message, str) for message in messages):
        raise ValueError("Hazır mesajlar metin olmalı")
    return document, messages, hashlib.sha256(raw).hexdigest()


def read_message_bank(path: Path) -> Dict[str, Any]:
    _, messages, revision = _read(path)
    return {"messages": messages, "revision": revision}


def save_message_bank(path: Path, messages: List[str], revision: str, require_dm_suffix: bool = True) -> Dict[str, Any]:
    """Hazır mesajları atomik ve versiyonlu olarak kaydeder."""
    if not 1 <= len(messages) <= 500:
        raise ValueError("Hazır mesaj sayısı 1–500 arasında olmalı")
    normalized = [message.strip() for message in messages]
    valid_suffixes = ("bayanlar dm", "kızlar dm", "dm")
    if require_dm_suffix:
        if any(
            not message
            or len(message) > 4096
            or not any(message.lower().endswith(suffix) for suffix in valid_suffixes)
            for message in normalized
        ):
            raise ValueError("Her mesaj 1–4096 karakter olmalı ve 'Kızlar DM', 'Bayanlar DM' veya 'DM' ile bitmeli")
    else:
        if any(not message or len(message) > 4096 for message in normalized):
            raise ValueError("Her mesaj 1–4096 karakter olmalı")
    if len(set(normalized)) != len(normalized):
        raise ValueError("Aynı mesaj iki kez eklenemez")
    document, _, current_revision = _read(path)
    if revision != current_revision:
        raise MessageBankConflict("Mesaj listesi başka bir yerde değişti; yenileyip tekrar deneyin")
    document["engaging_messages"] = normalized
    encoded = (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".baron-messages-", delete=False) as output:
            temporary = Path(output.name)
            os.fchmod(output.fileno(), stat.S_IMODE(path.stat().st_mode))
            output.write(encoded)
            output.flush()
            os.fsync(output.fileno())
        # Detect external edits made while the new JSON was being prepared.
        if hashlib.sha256(path.read_bytes()).hexdigest() != current_revision:
            raise MessageBankConflict("Mesaj listesi kaydetme sırasında değişti; tekrar deneyin")
        os.replace(temporary, path)
        temporary = None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return {"messages": normalized, "revision": hashlib.sha256(encoded).hexdigest()}
