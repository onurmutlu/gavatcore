import sqlite3
import pytest
from character_engine.adaptive_persona import Scope, RuleStore
from character_engine.adaptive_feedback import Feedback, propose_from_feedback

def test_feedback_pending():
    store = RuleStore(sqlite3.connect(":memory:"))
    scope = Scope("tenant", "lale")
    feedback = Feedback("Long answer", "Short answer")
    extractor = lambda _: '{"category":"verbosity","rule":"Prefer concise answers"}'
    with pytest.raises(PermissionError):
        propose_from_feedback(store, scope, feedback, extractor)
    rule_id = propose_from_feedback(store, scope, feedback, extractor, consent=True)
    assert store.approved(scope) == []
    store.review(scope, rule_id, "approved")
    assert store.approved(scope) == ["Prefer concise answers"]

@pytest.mark.parametrize("raw", ["not json", "[]", '{"category":"bad","rule":"x"}', '{"category":"tone","rule":12}'])
def test_invalid_extraction(raw):
    store = RuleStore(sqlite3.connect(":memory:"))
    with pytest.raises(ValueError):
        propose_from_feedback(store, Scope("a","b"), Feedback("a","b"), lambda _: raw, consent=True)
