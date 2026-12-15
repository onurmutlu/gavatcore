import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PERSONA_PATH = ROOT / "data" / "personas" / "babagavat.json"


def test_gawatbaba_persona_has_distinct_flirt_voice_and_message_pool() -> None:
    persona = json.loads(PERSONA_PATH.read_text(encoding="utf-8"))
    character = persona["persona"]
    messages = persona["engaging_messages"]
    replies = persona["reply_messages"]

    assert "sokak zekâsı" in character["core_traits"]
    assert "karşılıklı flört" in character["mission"]
    assert len(messages) >= 40
    assert len(messages) == len(set(messages))
    assert all(isinstance(message, str) and message.strip() for message in messages)
    assert not any(word in reply.casefold() for reply in replies for word in ("moruk", "evlat", "oğlum"))


def test_gawatbaba_aliases_use_babagavat_as_live_persona_source() -> None:
    from launchers.global_launcher import BotRegistry

    registry = BotRegistry()
    canonical = registry.get("babagavat")

    assert canonical is not None
    assert canonical.persona_file == PERSONA_PATH
    assert registry.get("gawatbaba") is canonical
    assert registry.get("gawat_baba") is canonical
    assert registry.get("baba_gavat") is canonical
    assert canonical.raw_persona["persona"]["archetype"].startswith("Sokak zekâlı")


def test_universal_character_manager_resolves_live_gawatbaba_alias() -> None:
    from gpt.universal_character_manager import UniversalCharacterManager

    manager = UniversalCharacterManager(personas_dir=str(PERSONA_PATH.parent))

    assert manager.get_character("gawatbaba") is manager.get_character("babagavat")
    assert manager.get_character("gawat_baba") is manager.get_character("babagavat")
