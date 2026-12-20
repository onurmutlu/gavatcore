"""GAVATCore character engine with lazy legacy exports."""
from importlib import import_module

__version__ = "2.0.0"
_exports = {
    "CharacterManager": "character_manager",
    "CharacterConfig": "character_manager",
    "GPTReplyGenerator": "gpt_reply_generator",
    "PersonalityRouter": "personality_router",
    "ReplyType": "personality_router",
    "FallbackReplyManager": "fallback_reply_manager",
    "MemoryContextTracker": "memory_context_tracker",
}
__all__ = list(_exports)

def __getattr__(name):
    if name not in _exports:
        raise AttributeError(name)
    value = getattr(import_module("." + _exports[name], __name__), name)
    globals()[name] = value
    return value
