import sqlite3
from character_engine.adaptive_persona import Scope
from character_engine.adaptive_external_consent import ExternalConsent

def test_external_consent():
    db=sqlite3.connect(":memory:")
    c=ExternalConsent(db)
    s=Scope("telegram:1","2")
    assert not c.allowed(s,"u")
    c.set(s,"u",True)
    assert ExternalConsent(db).allowed(s,"u")
    assert not c.allowed(s,"other")
    assert not c.allowed(Scope("1","2"),"u")
    c.set(s,"u",False)
    assert not c.allowed(s,"u")
