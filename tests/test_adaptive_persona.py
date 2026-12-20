import sqlite3
import pytest
from character_engine.adaptive_persona import Scope, RuleStore, compile_context

def test_approval_and_isolation():
    store = RuleStore(sqlite3.connect(":memory:"))
    a, b = Scope("a", "lale"), Scope("b", "lale")
    rule = store.propose(a, "Keep replies concise")
    assert store.propose(a, "Keep replies concise") == rule
    assert store.approved(a) == []
    with pytest.raises(LookupError):
        store.review(b, rule, "approved")
    store.review(a, rule, "approved")
    assert store.approved(a) == ["Keep replies concise"]
    assert store.approved(b) == []
    store.review(a, rule, "archived")
    assert store.approved(a) == []

def test_context_separation():
    system, context = compile_context("Lale AI", ["Be concise"], ["Example memory"])
    assert "Be concise" in system
    assert "Example memory" not in system
    assert "Example memory" in context

def test_invalid_rule():
    store = RuleStore(sqlite3.connect(":memory:"))
    with pytest.raises(ValueError):
        store.propose(Scope("a", "lale"), " ")
