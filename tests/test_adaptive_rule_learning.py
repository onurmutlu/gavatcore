import sqlite3
import pytest
from character_engine.adaptive_persona import Scope
from character_engine.adaptive_rule_learning import extract_rule

def test_disabled():
    db=sqlite3.connect(":memory:")
    args=dict(actor="op",authorize=lambda *a:True,client=None,model="test",reserve_budget=lambda *a:False)
    assert extract_rule(db,Scope("1","2"),1,**args) is None
    args["authorize"]=lambda *a:False
    with pytest.raises(PermissionError):
        extract_rule(db,Scope("1","2"),1,**args)
