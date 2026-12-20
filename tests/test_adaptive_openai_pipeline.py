import sqlite3
from types import SimpleNamespace
from character_engine.adaptive_consent import TrainingConsent
from character_engine.adaptive_persona import Scope
from character_engine.adaptive_openai_pipeline import ingest_openai

def test_openai_pipeline():
    db=sqlite3.connect(":memory:")
    scope=Scope("telegram:1","2")
    calls=[]
    def create(**kw):
        calls.append(kw)
        return SimpleNamespace(output_text='{"input":"generic request","output":"generic reply"}')
    args=dict(client=SimpleNamespace(responses=SimpleNamespace(create=create)),model="test-model",
              reserve_budget=lambda *a:True,external_consent=lambda *a:True,enabled=True)
    def run():
        return ingest_openai(db,scope,"u","alice@example.com","reply",**args)
    assert run() is None
    TrainingConsent(db).set(scope,"u",True)
    args["external_consent"]=lambda *a:False
    assert run() is None and not calls
    args["external_consent"]=lambda *a:True
    assert run()
    assert calls[0]["store"] is False
    assert "alice@example.com" not in calls[0]["input"]
