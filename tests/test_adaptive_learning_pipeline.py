import sqlite3
from character_engine.adaptive_persona import Scope
from character_engine.adaptive_learning_pipeline import LearningPipeline

def test_pipeline():
    calls=[]
    def generalize(a,b):
        calls.append((a,b))
        return {"input":"generic request","output":"generic response"}
    p=LearningPipeline(sqlite3.connect(":memory:"),generalize)
    scope=Scope("telegram:1","2")
    assert p.ingest(scope,"u","alice@example.com","reply",operator_enabled=True) is None
    assert not calls
    p.consent.set(scope,"u",True)
    assert p.ingest(scope,"u","alice@example.com","reply") is None
    rid=p.ingest(scope,"u","alice@example.com","reply",operator_enabled=True)
    assert rid and calls[0][0]=="[EMAIL]"
    assert not p.dataset.export_jsonl(scope,consent_check=lambda _:True)
    p.consent.set(scope,"u",False)
    assert p.ingest(scope,"u","message","reply",operator_enabled=True) is None
