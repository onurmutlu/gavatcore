"""Safe default character definitions for the legacy registry."""

from typing import List, Optional

from handlers.universal_character_system import CharacterConfig, CharacterType, register_character


def _character(name, display_name, character_type, personality, *, age=25, nationality="Türk"):
    return CharacterConfig(
        name=name,
        display_name=display_name,
        age=age,
        nationality=nationality,
        character_type=character_type,
        personality=personality,
        languages=["Türkçe"],
    )


def create_lara_character() -> CharacterConfig:
    return _character("Lara", "🌹 Lara", CharacterType.PLAYFUL, ["neşeli", "samimi"])


def create_geisha_character() -> CharacterConfig:
    return _character("Geisha", "🌸 Geisha", CharacterType.MYSTERIOUS, ["zarif", "sakin"])


def create_babagavat_character() -> CharacterConfig:
    return _character(
        "BabaGavat", "👑 Gavat Baba", CharacterType.LEADER, ["deneyimli", "yardımsever"], age=35
    )


def create_friendly_character() -> CharacterConfig:
    return _character("Maya", "😊 Maya", CharacterType.FRIENDLY, ["samimi", "pozitif"], age=22)


def create_mysterious_character() -> CharacterConfig:
    return _character("Noir", "🖤 Noir", CharacterType.MYSTERIOUS, ["düşünceli", "gizemli"], age=28)


def create_custom_character(
    name: str,
    character_type: CharacterType,
    age: int = 25,
    nationality: str = "Türk",
    personality: Optional[List[str]] = None,
    special_words: Optional[List[str]] = None,
    vip_services: Optional[dict] = None,
) -> CharacterConfig:
    character = _character(
        name,
        f"✨ {name}",
        character_type,
        personality or ["samimi", "yardımsever"],
        age=age,
        nationality=nationality,
    )
    character.special_words = list(special_words or [])
    character.vip_services = dict(vip_services or {})
    return character


def register_all_characters() -> None:
    for character_id, factory in {
        "lara": create_lara_character,
        "geisha": create_geisha_character,
        "babagavat": create_babagavat_character,
        "maya": create_friendly_character,
        "noir": create_mysterious_character,
    }.items():
        register_character(character_id, factory())


def get_character_by_username(username: str) -> Optional[str]:
    normalized = (username or "").casefold().lstrip("@")
    return {
        "lara": "lara",
        "yayincilara": "lara",
        "geisha": "geisha",
        "xxxgeisha": "geisha",
        "babagavat": "babagavat",
        "gavat": "babagavat",
        "maya": "maya",
        "noir": "noir",
    }.get(normalized)


def get_character_by_type(character_type: CharacterType) -> List[str]:
    register_all_characters()
    from handlers.universal_character_system import character_manager

    return [
        character_id
        for character_id, character in character_manager.characters.items()
        if character.character_type == character_type
    ]
