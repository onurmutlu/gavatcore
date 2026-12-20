import sys
import pytest
from scripts.adaptive_feedback_submit import main

def test_no_paid_approval(monkeypatch,tmp_path):
    monkeypatch.setattr(sys,"argv",["submit","--db",str(tmp_path/"db"),"--budget-db",str(tmp_path/"budget"),"--tenant","1","--bot","2","--subject","3","--model","test","--cap-microusd","100","--request-ceiling-microusd","10"])
    with pytest.raises(SystemExit) as exc:
        main()
    assert exc.value.code==2
    assert not (tmp_path/"budget").exists()
