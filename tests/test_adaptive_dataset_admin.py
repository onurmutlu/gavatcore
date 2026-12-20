import sqlite3
import pytest
from character_engine.adaptive_persona import Scope
from character_engine.adaptive_dataset_admin import DatasetAdmin

def test_admin():
    a=DatasetAdmin(sqlite3.connect(":memory:"),lambda actor,scope,action:actor==scope.tenant)
    s=Scope("1","2")
    rid=a.store.add(s,"u",{"input":"question","output":"reply","status":"pending_privacy_review"},consent=True)
    with pytest.raises(PermissionError):
        a.list("2",s)
    assert a.metrics("1",s)["pending"]==1
    with pytest.raises(PermissionError):
        a.review("1",s,rid,approve=True)
    a.review("1",s,rid,approve=True,privacy_reviewed=True)
    assert a.metrics("1",s)["approved"]==1
    a.review("1",s,rid,approve=False)
    assert not a.list("1",s)
