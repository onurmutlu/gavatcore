"""Shared, atomic Baron settings and group directory for the MiniApp and bot."""

from __future__ import annotations

import fcntl
import json
import os
from pathlib import Path
import tempfile
from typing import Any, Dict, List, Optional

from core.data_paths import DATA_DIR

ROOT = Path(__file__).resolve().parents[3]
SETTINGS_PATH = DATA_DIR / "runtime/baron_panel_settings.json"
GROUPS_PATH = DATA_DIR / "runtime/baron_joined_groups.json"


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _atomic_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=str(path.parent))
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, 0o600)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def read_panel_settings() -> Optional[Dict[str, Any]]:
    value = _read_json(SETTINGS_PATH)
    return value if isinstance(value, dict) else None


def update_panel_settings(changes: Dict[str, Any]) -> Dict[str, Any]:
    """Merge settings under a file lock so Telegram commands and UI do not race."""
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    lock_path = SETTINGS_PATH.with_suffix(".lock")
    with lock_path.open("a+") as lock:
        os.chmod(lock_path, 0o600)
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        current = read_panel_settings() or {}
        current.update(changes)
        _atomic_json(SETTINGS_PATH, current)
        fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
    return current


def read_group_catalog() -> List[Dict[str, Any]]:
    value = _read_json(GROUPS_PATH)
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def save_group_catalog(groups: List[Dict[str, Any]]) -> None:
    _atomic_json(GROUPS_PATH, groups)
