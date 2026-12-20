import sqlite3
import pytest
from character_engine.adaptive_persona import Scope, RuleStore
from character_engine.adaptive_memory import MemoryStore
from character_engine.adaptive_admin import AdaptiveAdmin

def test_admin_permissions():
    db=sqlite3.connect(":memory:")
    rules=RuleStore(db)
    admin=AdaptiveAdmin(rules,MemoryStore(db),lambda actor,scope,action: actor==scope.tenant)
    a,b=Scope("a","lale"),Scope("b","lale")
    rid=rules.propose(a,"Be concise")
    assert admin.list_rules("a",a)[0]["id"]==rid
    assert admin.list_rules("b",b)==[]
    with pytest.raises(PermissionError):
        admin.review("b",a,rid,"approved")
    admin.review("a",a,rid,"approved")
    assert admin.list_rules("a",a,"approved")[0]["id"]==rid
