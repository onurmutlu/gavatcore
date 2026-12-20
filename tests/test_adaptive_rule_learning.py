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

def test_approved_example():
    from types import SimpleNamespace
    from character_engine.adaptive_dataset import DatasetStore
    from character_engine.adaptive_consent import TrainingConsent
    from character_engine.adaptive_external_consent import ExternalConsent
    from character_engine.adaptive_persona import RuleStore
    db=sqlite3.connect(":memory:")
    scope=Scope("1","2")
    t,e=TrainingConsent(db),ExternalConsent(db)
    t.set(scope,"3",True)
    e.set(scope,"3",True)
    store=DatasetStore(db)
    rid=store.add(scope,"3",{"input":"generic question","output":"concise answer","status":"pending_privacy_review"},consent=True)
    calls=[]
    def create(**kw):
        calls.append(kw)
        return SimpleNamespace(output_text='{"category":"verbosity","rule":"Prefer concise answers."}')
    args=dict(actor="op",authorize=lambda *a:True,client=SimpleNamespace(responses=SimpleNamespace(create=create)),model="test",reserve_budget=lambda *a:True,enabled=True)
    assert extract_rule(db,scope,rid,**args) is None
    store.approve(scope,rid,privacy_reviewed=True)
    assert extract_rule(db,scope,rid,**args) is not None
    assert not RuleStore(db).approved(scope)
    assert len(calls)==1
    e.set(scope,"3",False)
    assert extract_rule(db,scope,rid,**args) is None
    assert len(calls)==1
