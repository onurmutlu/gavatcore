"""Compatibility facade for the legacy universal-character registry."""

from typing import Any, Dict, Optional

from handlers.character_definitions import get_character_by_username, register_all_characters
from handlers.universal_character_system import character_manager, is_character_registered


def initialize_universal_characters() -> bool:
    register_all_characters()
    return True


def detect_character_from_profile(profile: Dict[str, Any]) -> Optional[str]:
    if not profile:
        return None
    direct = get_character_by_username(str(profile.get("username", "")))
    if direct:
        return direct
    searchable = " ".join(
        (
            str(profile.get("display_name", "")),
            str(profile.get("type", "")),
            " ".join(map(str, profile.get("personality", []))),
        )
    ).casefold()
    for token, character_id in (
        ("lara", "lara"),
        ("geisha", "geisha"),
        ("gavat", "babagavat"),
        ("baba", "babagavat"),
        ("lider", "babagavat"),
        ("maya", "maya"),
        ("noir", "noir"),
    ):
        if token in searchable:
            return character_id
    return None


def is_universal_character(username: str, profile: Optional[Dict[str, Any]] = None) -> bool:
    initialize_universal_characters()
    character_id = get_character_by_username(username)
    if character_id is None and profile:
        character_id = detect_character_from_profile(profile)
    return bool(character_id and is_character_registered(character_id))


def get_universal_integration_stats() -> Dict[str, Any]:
    initialize_universal_characters()
    character_stats = {
        character_id: character_manager.get_stats(character_id)
        for character_id in character_manager.characters
    }
    return {
        "total_registered_characters": len(character_stats),
        "character_stats": character_stats,
        "summary": {"total_conversations": 0, "total_active_conversations": 0},
    }


def list_all_characters() -> Dict[str, Dict[str, Any]]:
    initialize_universal_characters()
    return {
        character_id: {
            "display_name": character.display_name,
            "character_type": character.character_type.value,
            "age": character.age,
            "nationality": character.nationality,
            "vip_services_count": len(character.vip_services),
        }
        for character_id, character in character_manager.characters.items()
    }
