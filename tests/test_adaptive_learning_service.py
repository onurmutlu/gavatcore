import sqlite3
from types import SimpleNamespace
import pytest
from character_engine.adaptive_persona import Scope
from character_engine.adaptive_learning_service import LearningService

def test_service():
    db=sqlite3.connect(":memory:")
    scope=Scope("telegram:1","2")
    calls=[]
    def create(**kw):
        calls.append(kw)
        return SimpleNamespace(output_text='{"input":"generic question","output":"generic reply"}')
    svc=LearningService(db,client=SimpleNamespace(responses=SimpleNamespace(create=create)),
        model="test",reserve_budget=lambda *a:True,authorize=lambda actor,*a:actor=="operator")
    with pytest.raises(PermissionError):
        svc.feedback("stranger",scope,"u","question","reply",enabled=True)
    svc.consent.set(scope,"u",True)
    assert svc.feedback("operator",scope,"u","question","reply",enabled=True) is None
    svc.external.set(scope,"u",True)
    for _ in range(2):
        rid=svc.feedback("operator",scope,"u","question","reply",enabled=True)
        svc.dataset.approve(scope,rid,privacy_reviewed=True)
    assert len(svc.export("operator",scope).splitlines())==1
    svc.external.set(scope,"u",False)
    assert not svc.export("operator",scope)
    assert len(calls)==2
