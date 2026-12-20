import sqlite3
import pytest
from character_engine.adaptive_persona import Scope
from character_engine.adaptive_dataset import DatasetStore

def test_dataset():
    store=DatasetStore(sqlite3.connect(":memory:"))
    scope=Scope("1","2")
    other=Scope("3","2")
    candidate={"input":"generic question","output":"generic answer","status":"pending_privacy_review"}
    with pytest.raises(PermissionError):
        store.add(scope,"subject",candidate,consent=False)
    rid=store.add(scope,"subject",candidate,consent=True)
    assert not store.export_jsonl(scope,consent_check=lambda _:True)
    with pytest.raises(LookupError):
        store.approve(other,rid,privacy_reviewed=True)
    store.approve(scope,rid,privacy_reviewed=True)
    assert not store.export_jsonl(scope,consent_check=lambda _:False)
    assert "generic answer" in store.export_jsonl(scope,consent_check=lambda _:True)
    assert not store.export_jsonl(other,consent_check=lambda _:True)
    store.revoke(scope,"subject")
    assert not store.export_jsonl(scope,consent_check=lambda _:True)
