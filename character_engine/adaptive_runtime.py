"""Offline orchestration with explicit opt-in and injected providers."""
from enum import Enum
from .adaptive_persona import Scope, RuleStore, compile_context
from .adaptive_memory import MemoryStore

class State(str, Enum):
    DISABLED = "disabled"
    ACTIVE = "active"
    PAUSED = "paused"

def transition(state: State, event: str) -> State:
    if event == "stop":
        return State.DISABLED
    if event == "opt_in":
        return State.ACTIVE
    if event == "pause" and state == State.ACTIVE:
        return State.PAUSED
    return state

class AdaptiveRuntime:
    def __init__(self, rules: RuleStore, memory: MemoryStore, providers: dict):
        self.rules, self.memory, self.providers = rules, memory, dict(providers)
    def draft(self, scope: Scope, user_id: str, persona: str, message: str,
              *, state: State, provider: str, authorize, moderate, memory_consent=False):
        if state != State.ACTIVE or not authorize() or not moderate(message):
            return None
        if not message.strip() or len(message)>4000:
            return None
        system, context = compile_context(persona, self.rules.approved(scope),
            self.memory.recall(scope,user_id,consent=memory_consent))
        if not authorize():
            return None
        # Provider adapter must keep system, retrieved data and user input separate.
        result = self.providers[provider](system, context, message)
        if not isinstance(result,str) or not result.strip() or len(result)>4000:
            return None
        if not moderate(result) or not authorize():
            return None
        return result

def reflect(candidate: str, expected: str, evaluator):
    """Return a validated evaluation; never activate a rule."""
    result = evaluator(candidate, expected)
    if not isinstance(result,dict) or set(result)!={"score","reason"}:
        raise ValueError("Invalid evaluation")
    if type(result["score"]) not in (int,float) or not 0<=result["score"]<=1:
        raise ValueError("Invalid score")
    if not isinstance(result["reason"],str) or len(result["reason"])>500:
        raise ValueError("Invalid reason")
    return result
