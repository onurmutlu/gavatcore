import sys
import pytest
from scripts.adaptive_feedback_submit import main

def test_no_paid_approval(monkeypatch,tmp_path):
    monkeypatch.setattr(sys,"argv",["submit","--db",str(tmp_path/"db"),"--budget-db",str(tmp_path/"budget"),"--tenant","1","--bot","2","--subject","3","--model","test","--cap-microusd","100","--request-ceiling-microusd","10"])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code==2
    assert not (tmp_path/"budget").exists()

def test_rule_review_cli(monkeypatch,tmp_path,capsys):
    import sqlite3
    import json
    from scripts.adaptive_review import main as review
    from character_engine.adaptive_persona import RuleStore
    from character_engine.adaptive_worker import worker_scope
    path=tmp_path/"adaptive.sqlite"
    scope=worker_scope(1,2)
    other=worker_scope(2,2)
    with sqlite3.connect(path) as db:
        store=RuleStore(db)
        rid=store.propose(scope,"Prefer concise answers.")
        other_id=store.propose(other,"Other tenant rule.")
    def run(*args):
        monkeypatch.setattr(sys,"argv",["review","--db",str(path),"--tenant","1","--bot","2",*args])
        review()
    run("rules")
    assert [x["id"] for x in json.loads(capsys.readouterr().out)]==[rid]
    with pytest.raises(SystemExit):
        run("rule-approve","--id",str(rid))
    with pytest.raises(LookupError):
        run("rule-approve","--id",str(other_id),"--privacy-reviewed")
    run("rule-approve","--id",str(rid),"--privacy-reviewed")
    with sqlite3.connect(path) as db:
        assert RuleStore(db).approved(scope)
        assert not RuleStore(db).approved(other)
    run("rule-archive","--id",str(rid))
    with sqlite3.connect(path) as db:
        assert not RuleStore(db).approved(scope)
