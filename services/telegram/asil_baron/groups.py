"""Discover Telegram groups and safely synchronize their IDs to ``.env``."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from typing import Any, Dict, Iterable, List, Sequence
import unicodedata

from telethon.utils import get_peer_id

from .env_store import update_env_file


@dataclass(frozen=True)
class TelegramGroup:
    title: str
    id: int
    username: str = ""
    is_admin: bool = False

    @property
    def public_url(self) -> str:
        return f"https://t.me/{self.username}" if self.username else ""


def parse_csv(raw: str) -> List[str]:
    return [item.strip() for item in raw.split(",") if item.strip()]


def normalize_name(value: str) -> str:
    value = unicodedata.normalize("NFKD", value.casefold()).replace("ı", "i")
    return "".join(character for character in value if not unicodedata.combining(character))


def matches_any(title: str, patterns: Sequence[str]) -> bool:
    normalized = normalize_name(title)
    return any(normalize_name(pattern) in normalized for pattern in patterns if pattern)


async def discover_joined_groups(client: Any) -> List[TelegramGroup]:
    groups: List[TelegramGroup] = []
    async for dialog in client.iter_dialogs():
        if not getattr(dialog, "is_group", False):
            continue
        entity = dialog.entity
        try:
            marked_id = int(get_peer_id(entity))
        except (TypeError, ValueError, AttributeError):
            marked_id = int(getattr(dialog, "id", getattr(entity, "id")))
        groups.append(
            TelegramGroup(
                title=getattr(dialog, "name", None) or "İsimsiz grup",
                id=marked_id,
                username=(getattr(entity, "username", None) or "").lstrip("@"),
                is_admin=bool(
                    getattr(entity, "creator", False) or getattr(entity, "admin_rights", None)
                ),
            )
        )
    return sorted(groups, key=lambda group: normalize_name(group.title))


async def resolve_group_identifiers(client: Any, identifiers: Sequence[str]) -> List[TelegramGroup]:
    """Resolve configured public usernames/IDs without sending or joining."""
    groups: List[TelegramGroup] = []
    for identifier in identifiers:
        entity = await client.get_entity(identifier)
        title = getattr(entity, "title", None) or getattr(entity, "first_name", None) or identifier
        groups.append(
            TelegramGroup(
                title=title,
                id=int(get_peer_id(entity)),
                username=(getattr(entity, "username", None) or "").lstrip("@"),
                is_admin=bool(
                    getattr(entity, "creator", False) or getattr(entity, "admin_rights", None)
                ),
            )
        )
    return groups


def unique_groups(groups: Iterable[TelegramGroup]) -> List[TelegramGroup]:
    by_id = {group.id: group for group in groups}
    return sorted(by_id.values(), key=lambda group: normalize_name(group.title))


def select_groups(groups: Iterable[TelegramGroup], patterns: Sequence[str]) -> List[TelegramGroup]:
    return [group for group in groups if matches_any(group.title, patterns)]


def _csv_ids(groups: Sequence[TelegramGroup]) -> str:
    return ",".join(str(group.id) for group in groups)


def _csv_usernames(groups: Sequence[TelegramGroup]) -> str:
    return ",".join(group.username for group in groups if group.username)


def sync_group_environment(
    env_path: Path,
    groups: Sequence[TelegramGroup],
    source_patterns: Sequence[str],
    invite_patterns: Sequence[str],
) -> Dict[str, List[TelegramGroup]]:
    """Write discovered IDs; never opt groups into announcements automatically."""
    sources = select_groups(groups, source_patterns)
    destinations = select_groups(groups, invite_patterns)
    administered = [group for group in groups if group.is_admin]
    updates = {
        "ARAYIS_SOURCE_GROUP_IDS": _csv_ids(sources),
        "ARAYIS_SOURCE_GROUP_USERNAMES": _csv_usernames(sources),
        "INVITE_DESTINATION_GROUP_IDS": _csv_ids(destinations),
        "INVITE_DESTINATION_GROUP_USERNAMES": _csv_usernames(destinations),
        "ADMINISTERED_GROUP_IDS": _csv_ids(administered),
        "ADMINISTERED_GROUP_USERNAMES": _csv_usernames(administered),
    }

    public_destinations = [group for group in destinations if group.public_url]
    if len(public_destinations) == 1:
        updates["ASILBARON_INVITE_URL"] = public_destinations[0].public_url

    update_env_file(env_path, updates)
    return {
        "sources": sources,
        "destinations": destinations,
        "administered": administered,
    }


def parse_group_ids(raw: str) -> List[int]:
    values: List[int] = []
    for item in parse_csv(raw):
        if not re.fullmatch(r"-?\d+", item):
            raise ValueError(f"Geçersiz Telegram grup ID'si: {item}")
        values.append(int(item))
    return values
