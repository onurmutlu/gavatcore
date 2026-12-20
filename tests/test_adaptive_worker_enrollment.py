import sqlite3
from character_engine.adaptive_worker import worker_learning_command, worker_scope
from character_engine.adaptive_consent import TrainingConsent
from character_engine.adaptive_external_consent import ExternalConsent

def test_enrollment(tmp_path):
    path=str(tmp_path/"adaptive.sqlite")
    def cmd(text,delivered=False,enabled=True):
        return worker_learning_command(path,1,2,3,text,enabled,delivered)
    scope=worker_scope(1,2)
    cmd("/learn_on")
    cmd("/learn_confirm")
    db=sqlite3.connect(path)
    try:
        t,e=TrainingConsent(db),ExternalConsent(db)
        assert not t.allowed(scope,"3")
        cmd("/learn_on",True)
        cmd("/learn_confirm")
        assert t.allowed(scope,"3")
        assert not e.allowed(scope,"3")
        cmd("/learn_openai_on")
        cmd("/learn_openai_confirm")
        assert not e.allowed(scope,"3")
        cmd("/learn_openai_on",True)
        cmd("/learn_openai_confirm")
        assert e.allowed(scope,"3")
        cmd("/learn_off",enabled=False)
        assert not t.allowed(scope,"3")
        assert not e.allowed(scope,"3")
        cmd("/learn_confirm")
        assert not t.allowed(scope,"3")
    finally:
        db.close()
