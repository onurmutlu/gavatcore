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

def test_provenance_revocation():
    from character_engine.adaptive_persona import RuleStore
    from character_engine.adaptive_consent import TrainingConsent
    from character_engine.adaptive_external_consent import ExternalConsent
    from character_engine.adaptive_provenance import record_source
    db=sqlite3.connect(":memory:")
    scope,other=Scope("1","2"),Scope("2","2")
    rules=RuleStore(db)
    training=TrainingConsent(db)
    external=ExternalConsent(db)
    training.set(scope,"3",True)
    external.set(scope,"3",True)
    rid=rules.propose(scope,"Generic rule")
    unrelated=rules.propose(other,"Generic rule")
    record_source(db,scope,rid,"3",1)
    rules.review(scope,rid,"approved")
    rules.review(other,unrelated,"approved")
    external.set(scope,"3",False)
    assert not rules.approved(scope)
    assert rules.approved(other)==["Generic rule"]
    assert training.allowed(scope,"3")

def test_legacy_quarantine():
    from character_engine.adaptive_persona import RuleStore
    from character_engine.adaptive_provenance import record_source,quarantine_untracked
    db=sqlite3.connect(":memory:")
    scope,other=Scope("1","2"),Scope("2","2")
    rules=RuleStore(db)
    for s,rule in [(scope,"Legacy"),(scope,"Tracked"),(other,"Other")]:
        rid=rules.propose(s,rule)
        rules.review(s,rid,"approved")
        if rule=="Tracked":
            record_source(db,s,rid,"3",1)
    assert quarantine_untracked(db,scope)==1
    assert rules.approved(scope)==["Tracked"]
    assert rules.approved(other)==["Other"]
    assert quarantine_untracked(db,scope)==0

def test_rule_queue_revocation():
    from character_engine.adaptive_rule_queue import RuleQueue
    from character_engine.adaptive_dataset import DatasetStore
    db=sqlite3.connect(":memory:")
    scope=Scope("1","2")
    queue=RuleQueue(db)
    queue.training.set(scope,"3",True)
    queue.external.set(scope,"3",True)
    store=DatasetStore(db)
    cid=store.add(scope,"3",{"input":"generic question","output":"generic answer","status":"pending_privacy_review"},consent=True)
    assert not queue.enqueue(scope,cid)
    store.approve(scope,cid,privacy_reviewed=True)
    assert queue.enqueue(scope,cid)
    assert not queue.enqueue(scope,cid)
    queue.external.set(scope,"3",False)
    assert queue.run_one(scope,actor="op",authorize=lambda *a:True,client=None,model="test",reserve_budget=lambda *a:False,enabled=True) is None
    assert db.execute("SELECT status FROM adaptive_rule_queue").fetchone()[0]=="skipped"

def test_queue_recovery_and_batch():
    import pytest
    from character_engine.adaptive_rule_queue import RuleQueue
    db=sqlite3.connect(":memory:")
    scope,other=Scope("1","2"),Scope("2","2")
    queue=RuleQueue(db)
    with db:
        for s in (scope,other):
            db.execute("INSERT INTO adaptive_rule_queue VALUES(?,?,1,'running')",(s.tenant,s.persona))
    auth=lambda *a:True
    with pytest.raises(ValueError):
        queue.recover_interrupted(scope,actor="op",authorize=auth)
    assert queue.recover_interrupted(scope,actor="op",authorize=auth,worker_stopped=True)==1
    assert db.execute("SELECT status FROM adaptive_rule_queue WHERE tenant='2'").fetchone()[0]=="running"
    assert queue.drain(scope,enabled=False)==[]
    with pytest.raises(ValueError):
        queue.drain(scope,limit=101)
