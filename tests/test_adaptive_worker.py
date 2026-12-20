import sqlite3
import pytest
from character_engine.adaptive_persona import Scope, RuleStore
from character_engine.adaptive_worker import worker_scope, worker_instructions

def test_worker_isolation(tmp_path):
    path = str(tmp_path / "adaptive.sqlite")
    db = sqlite3.connect(path)
    store = RuleStore(db)
    for scope, rule in [(Scope("1","2"),"saas-only"), (worker_scope(1,2),"worker-only"), (worker_scope(3,2),"other-worker")]:
        rid = store.propose(scope,rule)
        store.review(scope,rid,"approved")
    store.propose(worker_scope(1,2),"pending-only")
    db.close()
    result = worker_instructions(path,1,2,"base")
    assert "worker-only" in result
    assert all(x not in result for x in ["saas-only","other-worker","pending-only"])
    assert "AI identity" in result

def test_invalid_worker_scope():
    with pytest.raises(ValueError):
        worker_scope(0,2)
    with pytest.raises(ValueError):
        worker_instructions("relative.db",1,2,"base")
