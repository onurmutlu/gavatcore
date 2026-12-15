"""Small, dependency-free character registry used by legacy integrations.

The richer conversational implementation lives under :mod:`gpt`. This module
keeps the public registry API stable without starting network clients.
"""

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


class CharacterType(Enum):
    FLIRTY = "flirty"
    SEDUCTIVE = "seductive"
    LEADER = "leader"
    FRIENDLY = "friendly"
    PROFESSIONAL = "professional"
    PLAYFUL = "playful"
    MYSTERIOUS = "mysterious"
    DOMINANT = "dominant"


@dataclass
class CharacterConfig:
    name: str
    display_name: str
    age: int
    nationality: str
    character_type: CharacterType
    personality: List[str]
    languages: List[str]
    min_response_delay: float = 1.0
    max_response_delay: float = 3.0
    emoji_usage: bool = True
    special_words: List[str] = field(default_factory=list)
    vip_services: Dict[str, Dict[str, str]] = field(default_factory=dict)
    payment_info: Dict[str, str] = field(default_factory=dict)
    sales_focus: bool = False


@dataclass
class ConversationState:
    user_id: int
    message_count: int = 0
    metadata: Dict[str, Any] = field(default_factory=dict)


class UniversalCharacterSystem:
    def __init__(self) -> None:
        self.characters: Dict[str, CharacterConfig] = {}

    def add_character(self, name: str, character: CharacterConfig) -> None:
        self.characters[name.casefold()] = character

    def get_character(self, name: str) -> Optional[CharacterConfig]:
        return self.characters.get(name.casefold())

    def get_stats(self, name: str) -> Dict[str, Any]:
        character = self.get_character(name)
        if character is None:
            return {}
        return {
            "name": character.name,
            "display_name": character.display_name,
            "character_type": character.character_type.value,
            "total_conversations": 0,
            "active_conversations": 0,
        }

    @staticmethod
    def _get_fallback_response(character: CharacterConfig, state: ConversationState) -> str:
        return f"Merhaba, ben {character.name}. Nasıl yardımcı olabilirim?"


character_manager = UniversalCharacterSystem()


def register_character(name: str, character: CharacterConfig) -> None:
    character_manager.add_character(name, character)


def is_character_registered(name: str) -> bool:
    return character_manager.get_character(name) is not None


def get_character_stats(name: str) -> Dict[str, Any]:
    return character_manager.get_stats(name)


async def handle_character_dm(*args: Any, **kwargs: Any) -> bool:
    """Compatibility hook; delivery stays in the active DM handler."""
    return False


async def handle_character_group_message(*args: Any, **kwargs: Any) -> bool:
    """Compatibility hook; unsolicited group messaging stays disabled."""
    return False
