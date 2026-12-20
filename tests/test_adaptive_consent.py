import sqlite3
from character_engine.adaptive_persona import Scope
from character_engine.adaptive_consent import TrainingConsent
from character_engine.adaptive_dataset import DatasetStore

def test_consent(tmp_path):
    path = tmp_path / "consent.db"
    db = sqlite3.connect(path)
    scope, other = Scope("1","2"), Scope("3","2")
    consent = TrainingConsent(db)
    assert not consent.allowed(scope,"subject")
    consent.set(scope,"subject",True)
    assert not consent.allowed(other,"subject")
    dataset = DatasetStore(db)
    rid = dataset.add(scope,"subject",{"input":"generic","output":"reply","status":"pending_privacy_review"},consent=consent.allowed(scope,"subject"))
    dataset.approve(scope,rid,privacy_reviewed=True)
    db.close()
    db = sqlite3.connect(path)
    consent = TrainingConsent(db)
    assert consent.allowed(scope,"subject")
    consent.set(scope,"subject",False)
    assert not consent.allowed(scope,"subject")
    assert not DatasetStore(db).export_jsonl(scope,consent_check=lambda _:True)
    db.close()
